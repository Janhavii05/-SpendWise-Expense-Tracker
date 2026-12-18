import os, sqlite3, csv, io
from datetime import date
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, g, Response
from werkzeug.security import generate_password_hash, check_password_hash
app=Flask(__name__); app.secret_key=os.environ.get("SPENDWISE_SECRET","dev-secret-change-before-deployment")
DB=os.path.join(os.path.dirname(__file__),"spendwise.db")
CATS=["Food","Shopping","Travel","Education","Bills","Health","Entertainment","Other"]
def conn():
    if "db" not in g: g.db=sqlite3.connect(DB); g.db.row_factory=sqlite3.Row
    return g.db
@app.teardown_appcontext
def close(_):
    d=g.pop("db",None)
    if d: d.close()
def init():
    with sqlite3.connect(DB) as d:
        d.executescript("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT,email TEXT UNIQUE,password TEXT,budget REAL DEFAULT 20000);
        CREATE TABLE IF NOT EXISTS tx(id INTEGER PRIMARY KEY,user_id INTEGER,title TEXT,category TEXT,amount REAL,kind TEXT,day TEXT,notes TEXT,FOREIGN KEY(user_id) REFERENCES users(id));""")
def auth(f):
    @wraps(f)
    def w(*a,**k):
        if "uid" not in session: return redirect(url_for("login"))
        return f(*a,**k)
    return w
@app.context_processor
def common(): return dict(user=session.get("name"),cats=CATS,today=date.today().isoformat(),month=date.today().strftime("%B %Y"))
@app.route("/")
def home(): return redirect(url_for("dashboard") if "uid" in session else url_for("login"))
@app.route("/register",methods=["GET","POST"])
def register():
    if request.method=="POST":
        name=request.form["name"].strip(); email=request.form["email"].strip().lower(); pw=request.form["password"]
        if not name or len(pw)<6: flash("Enter your name and a password with at least 6 characters.","error")
        else:
            try:
                c=conn().execute("INSERT INTO users(name,email,password) VALUES(?,?,?)",(name,email,generate_password_hash(pw))); conn().commit()
                session.update(uid=c.lastrowid,name=name); return redirect(url_for("dashboard"))
            except sqlite3.IntegrityError: flash("Email already registered.","error")
    return render_template("auth.html",register=True)
@app.route("/login",methods=["GET","POST"])
def login():
    if request.method=="POST":
        u=conn().execute("SELECT * FROM users WHERE email=?",(request.form["email"].lower().strip(),)).fetchone()
        if u and check_password_hash(u["password"],request.form["password"]): session.update(uid=u["id"],name=u["name"]); return redirect(url_for("dashboard"))
        flash("Incorrect email or password.","error")
    return render_template("auth.html",register=False)
@app.route("/logout")
def logout(): session.clear(); return redirect(url_for("login"))
@app.route("/dashboard")
@auth
def dashboard():
    m=date.today().strftime("%Y-%m"); uid=session["uid"]
    sums=conn().execute("""SELECT SUM(CASE WHEN kind='income' THEN amount ELSE 0 END) inc,SUM(CASE WHEN kind='expense' THEN amount ELSE 0 END) exp FROM tx WHERE user_id=? AND substr(day,1,7)=?""",(uid,m)).fetchone()
    inc=sums["inc"] or 0; exp=sums["exp"] or 0
    u=conn().execute("SELECT budget FROM users WHERE id=?",(uid,)).fetchone(); budget=u["budget"]
    cats=conn().execute("SELECT category,SUM(amount) total FROM tx WHERE user_id=? AND kind='expense' AND substr(day,1,7)=? GROUP BY category",(uid,m)).fetchall()
    days=conn().execute("SELECT day,SUM(amount) total FROM tx WHERE user_id=? AND kind='expense' AND substr(day,1,7)=? GROUP BY day ORDER BY day",(uid,m)).fetchall()
    recent=conn().execute("SELECT * FROM tx WHERE user_id=? ORDER BY day DESC,id DESC LIMIT 6",(uid,)).fetchall()
    return render_template("dashboard.html",inc=inc,exp=exp,balance=inc-exp,budget=budget,left=max(0,budget-exp),pct=min(100,exp/budget*100 if budget else 0),cats=cats,days=days,recent=recent)
@app.route("/transactions")
@auth
def transactions():
    rows=conn().execute("SELECT * FROM tx WHERE user_id=? ORDER BY day DESC,id DESC",(session["uid"],)).fetchall()
    return render_template("transactions.html",rows=rows)
@app.route("/add",methods=["GET","POST"])
@app.route("/edit/<int:tid>",methods=["GET","POST"])
@auth
def form(tid=None):
    item=conn().execute("SELECT * FROM tx WHERE id=? AND user_id=?",(tid,session["uid"])).fetchone() if tid else None
    if tid and not item: return redirect(url_for("transactions"))
    if request.method=="POST":
        try:
            title=request.form["title"].strip(); category=request.form["category"]; amount=float(request.form["amount"]); kind=request.form["kind"]; day=request.form["day"]; notes=request.form.get("notes","")
            if not title or amount<=0 or category not in CATS or kind not in ("income","expense"): raise ValueError()
            if tid: conn().execute("UPDATE tx SET title=?,category=?,amount=?,kind=?,day=?,notes=? WHERE id=? AND user_id=?",(title,category,amount,kind,day,notes,tid,session["uid"]))
            else: conn().execute("INSERT INTO tx(user_id,title,category,amount,kind,day,notes) VALUES(?,?,?,?,?,?,?)",(session["uid"],title,category,amount,kind,day,notes))
            conn().commit(); return redirect(url_for("transactions"))
        except (ValueError,KeyError): flash("Please enter valid details.","error")
    return render_template("form.html",item=item)
@app.post("/delete/<int:tid>")
@auth
def delete(tid): conn().execute("DELETE FROM tx WHERE id=? AND user_id=?",(tid,session["uid"])); conn().commit(); return redirect(url_for("transactions"))
@app.route("/budget",methods=["GET","POST"])
@auth
def budget():
    if request.method=="POST":
        try:
            v=float(request.form["budget"])
            if v<=0: raise ValueError()
            conn().execute("UPDATE users SET budget=? WHERE id=?",(v,session["uid"])); conn().commit(); flash("Budget updated.","success")
        except ValueError: flash("Enter a valid budget.","error")
    u=conn().execute("SELECT budget FROM users WHERE id=?",(session["uid"],)).fetchone()
    return render_template("budget.html",budget=u["budget"])
@app.route("/export")
@auth
def export():
    rows=conn().execute("SELECT day,title,category,kind,amount,notes FROM tx WHERE user_id=? ORDER BY day DESC",(session["uid"],)).fetchall()
    out=io.StringIO(); w=csv.writer(out); w.writerow(["Date","Title","Category","Type","Amount","Notes"]); w.writerows([tuple(r) for r in rows])
    return Response("\\ufeff"+out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=spendwise.csv"})
if __name__=="__main__": init(); app.run(debug=True)
