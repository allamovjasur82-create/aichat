import os, secrets, sqlite3, datetime
from flask import Flask, request, jsonify, session, render_template_string
from werkzeug.middleware.proxy_fix import ProxyFix
from anthropic import Anthropic

FREE, PAID = 10, 100
DB = os.environ.get("DB_PATH", "data.db")
ADMIN_KEY = os.environ["ADMIN_KEY"]

app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
app.permanent_session_lifetime = datetime.timedelta(days=365)
app.wsgi_app = ProxyFix(app.wsgi_app)
ai = Anthropic()  # ANTHROPIC_API_KEY muhit o'zgaruvchisidan olinadi


def query(sql, args=()):
    con = sqlite3.connect(DB)
    with con:
        cur = con.execute(sql, args)
        result = cur.fetchall(), cur.rowcount
    con.close()
    return result


query("CREATE TABLE IF NOT EXISTS codes(code TEXT PRIMARY KEY, user TEXT)")
query("CREATE TABLE IF NOT EXISTS usage(k TEXT, day TEXT, n INTEGER, PRIMARY KEY(k, day))")


def user_id():
    session.permanent = True
    if "uid" not in session:
        session["uid"] = secrets.token_hex(16)
    return session["uid"]


def status():
    uid = user_id()
    paid = bool(query("SELECT 1 FROM codes WHERE user=?", (uid,))[0])
    key = uid if paid else "ip:" + request.remote_addr
    day = datetime.date.today().isoformat()
    rows = query("SELECT n FROM usage WHERE k=? AND day=?", (key, day))[0]
    limit = PAID if paid else FREE
    return paid, key, day, limit, limit - (rows[0][0] if rows else 0)


@app.get("/")
def home():
    return render_template_string(PAGE)


@app.get("/me")
def me():
    paid, _, _, _, left = status()
    return jsonify(paid=paid, left=left)


@app.post("/redeem")
def redeem():
    code = request.json.get("code", "").strip().upper()
    # Bitta so'rovda tekshirib band qiladi: ikki kishi bir vaqtda ololmaydi
    changed = query("UPDATE codes SET user=? WHERE code=? AND user IS NULL", (user_id(), code))[1]
    return jsonify(ok=changed == 1)


@app.post("/chat")
def chat():
    text = request.json.get("text", "").strip()[:2000]
    if not text:
        return jsonify(error="Savol yozing."), 400
    _, key, day, limit, _ = status()
    query("INSERT OR IGNORE INTO usage VALUES(?,?,0)", (key, day))
    if not query("UPDATE usage SET n=n+1 WHERE k=? AND day=? AND n<?", (key, day, limit))[1]:
        return jsonify(error="Bugungi limit tugadi."), 429
    try:
        r = ai.messages.create(
            model="claude-haiku-5-5",
            max_tokens=1000,
            system="Foydalanuvchi tilida aniq va qisqa javob ber. Markdown ishlatma.",
            messages=[{"role": "user", "content": text}],
        )
    except Exception:
        app.logger.exception("AI xatosi")
        query("UPDATE usage SET n=n-1 WHERE k=? AND day=?", (key, day))
        return jsonify(error="Javob olinmadi. Qayta urinib ko'ring."), 502
    return jsonify(answer="".join(b.text for b in r.content if b.type == "text"))


@app.route("/admin", methods=["GET", "POST"])
def admin():
    new = []
    if request.method == "POST":
        if not secrets.compare_digest(request.form.get("key", "").encode(), ADMIN_KEY.encode()):
            return "Parol noto'g'ri", 403
        for _ in range(max(1, min(request.form.get("count", 1, type=int), 100))):
            code = "PRO-" + secrets.token_hex(6).upper()
            query("INSERT INTO codes(code) VALUES(?)", (code,))
            new.append(code)
    return render_template_string(ADMIN, new=new)


HEAD = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>:root{color-scheme:light dark}body{font:16px/1.5 system-ui;max-width:640px;margin:auto;padding:16px}
input,button{font:inherit;padding:10px;margin:4px 0}.row{display:flex;gap:8px}.row input{flex:1;min-width:0}
#log p{white-space:pre-wrap;border:1px solid #8886;border-radius:12px;padding:10px}</style>"""

ADMIN = HEAD + """<title>Admin</title><h2>Promokod yaratish</h2>
<form method="post"><input name="key" type="password" placeholder="Admin parol">
<input name="count" type="number" value="1" min="1" max="100"><button>Yaratish</button></form>
{% for c in new %}<p>{{ c }}</p>{% endfor %}"""

PAGE = HEAD + """<title>AI Yordamchi</title><h2>AI Yordamchi</h2>
<p id="st"></p>
<form class="row" id="rf"><input id="code" placeholder="Promokod"><button>Faollashtirish</button></form>
<div id="log"></div>
<form class="row" id="cf"><input id="q" placeholder="Savolingiz"><button id="send">Yuborish</button></form>
<script>
const $=id=>document.getElementById(id);
const post=(u,d)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)}).then(r=>r.json());
const add=t=>{const p=document.createElement('p');p.textContent=t;$('log').append(p);return p};
async function me(){
  const m=await (await fetch('/me')).json();
  $('st').textContent=(m.paid?'Premium':'Bepul')+': bugun '+m.left+' ta savol qoldi';
  $('rf').style.display=m.paid?'none':'';
}
$('rf').onsubmit=async e=>{
  e.preventDefault();
  const r=await post('/redeem',{code:$('code').value});
  if(r.ok)me();else $('st').textContent='Kod noto\\u2018g\\u2018ri yoki ishlatilgan.';
};
$('cf').onsubmit=async e=>{
  e.preventDefault();
  const text=$('q').value.trim();if(!text)return;
  $('q').value='';$('send').disabled=true;add('Siz: '+text);const out=add('...');
  try{const r=await post('/chat',{text});out.textContent=r.answer||r.error}
  catch(x){out.textContent='Aloqa uzildi. Qayta yuboring.'}
  $('send').disabled=false;me();
};
me();
</script>"""

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
