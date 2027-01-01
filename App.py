import os, secrets, sqlite3, time
from datetime import timedelta
from flask import Flask, request, jsonify, session, redirect, render_template_string
from werkzeug.middleware.proxy_fix import ProxyFix
from google import genai
from google.genai import types

LIMITS = {"free": 10, "plus": 60, "ultra": 300}  # har 4 soatda
WINDOW = 4 * 3600
MONTH = 30 * 86400
DB = os.environ.get("DB_PATH", "data.db")
ADMIN_KEY = os.environ["ADMIN_KEY"]

app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
app.permanent_session_lifetime = timedelta(days=365)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.wsgi_app = ProxyFix(app.wsgi_app)
ai = genai.Client(api_key=os.environ["GEMINI_API_KEY"])


def query(sql, args=()):
    con = sqlite3.connect(DB)
    with con:
        cur = con.execute(sql, args)
        result = cur.fetchall(), cur.rowcount
    con.close()
    return result


query("CREATE TABLE IF NOT EXISTS subs(uid TEXT PRIMARY KEY, plan TEXT, until INTEGER)")
query("CREATE TABLE IF NOT EXISTS hits(k TEXT PRIMARY KEY, start INTEGER, n INTEGER)")


def status():
    session.permanent = True
    if "id" not in session:
        session["id"] = str(10**9 + secrets.randbelow(9 * 10**9))
    uid, now = session["id"], int(time.time())
    row = query("SELECT plan, until FROM subs WHERE uid=? AND until>?", (uid, now))[0]
    plan, until = row[0] if row else ("free", 0)
    key = uid if row else "ip:" + request.remote_addr
    hit = query("SELECT start, n FROM hits WHERE k=? AND start>?", (key, now - WINDOW))[0]
    start, used = hit[0] if hit else (now, 0)
    return dict(id=uid, plan=plan, until=until, key=key,
                left=max(0, LIMITS[plan] - used), wait=start + WINDOW - now)


@app.get("/")
def home():
    return render_template_string(PAGE)


@app.get("/me")
def me():
    s = status()
    del s["key"]
    return jsonify(s)


@app.post("/chat")
def chat():
    text = request.json.get("text", "").strip()[:2000]
    if not text:
        return jsonify(error="Savol yozing."), 400
    s, now = status(), int(time.time())
    key = s["key"]
    query("INSERT OR IGNORE INTO hits VALUES(?,?,0)", (key, now))
    query("UPDATE hits SET start=?, n=0 WHERE k=? AND start<=?", (now, key, now - WINDOW))
    if not query("UPDATE hits SET n=n+1 WHERE k=? AND n<?", (key, LIMITS[s["plan"]]))[1]:
        return jsonify(error="Limit tugadi. Keyinroq qayting yoki tarif oling."), 429
    try:
        r = ai.models.generate_content(
            model="gemini-2.5-flash",
            contents=text,
            config=types.GenerateContentConfig(
                system_instruction="Foydalanuvchi tilida aniq va qisqa javob ber. Markdown ishlatma.",
                max_output_tokens=1000,
            ),
        )
        answer = (r.text or "").strip()
        if not answer:
            raise RuntimeError("Empty response")
    except Exception:
        app.logger.exception("AI xatosi")
        query("UPDATE hits SET n=n-1 WHERE k=? AND n>0", (key,))
        return jsonify(error="Javob olinmadi. Qayta urinib ko'ring."), 502
    return jsonify(answer=answer)


@app.route("/admin", methods=["GET", "POST"])
def admin():
    msg = ""
    logged = session.get("admin", 0) > time.time()
    if request.method == "POST" and "key" in request.form:
        if secrets.compare_digest(request.form["key"].encode(), ADMIN_KEY.encode()):
            session["admin"] = time.time() + 3600
            return redirect("/admin")
        time.sleep(2)
        msg = "Kod noto'g'ri."
    elif request.method == "POST" and logged:
        uid, plan = request.form.get("id", "").strip(), request.form.get("plan")
        if len(uid) == 10 and uid.isdigit() and plan in ("plus", "ultra"):
            query("INSERT OR REPLACE INTO subs VALUES(?,?,?)", (uid, plan, int(time.time()) + MONTH))
            msg = f"{uid} uchun {plan.upper()} 30 kunga yoqildi."
        else:
            msg = "ID 10 ta raqam bo'lishi kerak."
    return render_template_string(ADMIN, logged=logged, msg=msg)


HEAD = """<!doctype html><html lang="uz"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>:root{color-scheme:light dark;--bg:#e8f1fb;--card:#fff;--ink:#14294a;--acc:#245fa8;--on:#fff}
@media(prefers-color-scheme:dark){:root{--bg:#0a1530;--card:#14244a;--ink:#edf4ff;--acc:#9fd0ff;--on:#08172f}}
body{font:16px/1.5 system-ui;background:var(--bg);color:var(--ink);max-width:640px;margin:auto;padding:16px}
input,select,button,.buy{font:inherit;padding:10px 14px;margin:4px 0;border-radius:16px;border:1px solid #7fa8d666;background:var(--card);color:var(--ink)}
button,.buy{background:var(--acc);color:var(--on);text-decoration:none;display:inline-block;cursor:pointer}
.row{display:flex;gap:8px}.row input{flex:1;min-width:0}
#log p{white-space:pre-wrap;background:var(--card);border-radius:16px;padding:10px 14px}
.flake{position:fixed;top:-20px;color:#7fa8d6;pointer-events:none;animation:fall linear infinite}
@keyframes fall{to{transform:translateY(110vh) rotate(360deg)}}
@media(prefers-reduced-motion:reduce){.flake{display:none}}</style>"""

ADMIN = HEAD + """<title>Admin</title><h2>Admin panel</h2><p>{{ msg }}</p>
<form method="post">
{% if logged %}<input name="id" placeholder="Foydalanuvchi ID" inputmode="numeric">
<select name="plan"><option value="plus">Plus</option><option value="ultra">Ultra</option></select>
<button>Yuborish (1 oy)</button>
{% else %}<input name="key" type="password" placeholder="Maxfiy kod"><button>Kirish</button>{% endif %}
</form>"""

PAGE = HEAD + """<title>AI Yordamchi</title><h2>❄ AI Yordamchi</h2>
<p id="st"></p>
<details><summary>⭐ Tarif sotib olish</summary>
<p>Har 4 soatda: Bepul 10, Plus 60, Ultra 300 ta savol. Tarif 30 kun. Yozganda ID raqamingizni yuboring.</p>
<a class="buy" href="https://t.me/u4zbek" target="_blank" rel="noopener">@u4zbek</a>
<a class="buy" href="https://t.me/u0zbek" target="_blank" rel="noopener">Admin: @u0zbek</a></details>
<div id="log"></div>
<form class="row" id="cf"><input id="q" placeholder="Savolingiz"><button id="send">Yuborish</button></form>
<script>
const $=id=>document.getElementById(id);
const add=t=>{const p=document.createElement('p');p.textContent=t;$('log').append(p);return p};
async function me(){
  const m=await (await fetch('/me')).json();
  const h=Math.floor(m.wait/3600),d=Math.ceil(m.wait%3600/60);
  $('st').textContent='ID: '+m.id+' · '+m.plan.toUpperCase()+' · '+m.left+' ta savol qoldi'+(m.left?'':' · '+h+' soat '+d+' daqiqadan keyin yangilanadi');
}
$('cf').onsubmit=async e=>{
  e.preventDefault();
  const text=$('q').value.trim();if(!text)return;
  $('q').value='';$('send').disabled=true;add('Siz: '+text);const out=add('...');
  try{const r=await (await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})})).json();out.textContent=r.answer||r.error}
  catch(x){out.textContent='Aloqa uzildi. Qayta yuboring.'}
  $('send').disabled=false;me();
};
for(let i=0;i<25;i++){const s=document.createElement('span');s.className='flake';s.textContent='❄';s.style.cssText=`left:${Math.random()*96}%;opacity:.5;animation-duration:${8+Math.random()*10}s;animation-delay:-${Math.random()*18}s`;document.body.append(s)}
me();setInterval(me,60000);
</script>"""

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
