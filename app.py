import json, sqlite3
from pathlib import Path
from datetime import datetime, date
import requests
import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

DB = Path(__file__).with_name("trader.sqlite3")
API = "https://api.bithumb.com"
DEFAULT = {
    "budget": 500000, "order": 100000, "max_positions": 2,
    "mode": "자동 선정", "coins": ["KRW-BTC", "KRW-ETH"],
    "tp": 1.2, "sl": 0.8, "daily_stop": 10000,
    "loss_streak_stop": 3, "running": False
}
st.set_page_config(page_title="Bithumb Auto Trader v2", page_icon="📈", layout="wide")
st_autorefresh(interval=15000, key="refresh")

def db():
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    return c

def init():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, data TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY, cash REAL, realized REAL, day TEXT, day_pnl REAL, streak INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS positions(market TEXT PRIMARY KEY, qty REAL, entry REAL, cost REAL, tp REAL, sl REAL, opened TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, market TEXT, side TEXT, price REAL, qty REAL, pnl REAL, pct REAL, memo TEXT)")
        if not c.execute("SELECT 1 FROM settings WHERE id=1").fetchone():
            c.execute("INSERT INTO settings VALUES(1,?)", (json.dumps(DEFAULT),))
        if not c.execute("SELECT 1 FROM account WHERE id=1").fetchone():
            c.execute("INSERT INTO account VALUES(1,500000,0,?,0,0)", (date.today().isoformat(),))

def settings():
    with db() as c: d = json.loads(c.execute("SELECT data FROM settings WHERE id=1").fetchone()["data"])
    return {**DEFAULT, **d}

def save_settings(d):
    with db() as c: c.execute("UPDATE settings SET data=? WHERE id=1", (json.dumps(d),))

def acct():
    with db() as c: return dict(c.execute("SELECT * FROM account WHERE id=1").fetchone())

def update_acct(**kw):
    if kw:
        with db() as c: c.execute("UPDATE account SET "+",".join(k+"=?" for k in kw)+" WHERE id=1", tuple(kw.values()))

def positions():
    with db() as c: return [dict(x) for x in c.execute("SELECT * FROM positions")]

def log(market, side, price, qty, pnl=0, pct=0, memo=""):
    with db() as c:
        c.execute("INSERT INTO trades(at,market,side,price,qty,pnl,pct,memo) VALUES(?,?,?,?,?,?,?,?)",
                  (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),market,side,price,qty,pnl,pct,memo))

@st.cache_data(ttl=20)
def markets():
    r=requests.get(API+"/v1/market/all",params={"is_details":"false"},timeout=12); r.raise_for_status()
    return [x["market"] for x in r.json() if x["market"].startswith("KRW-")]

@st.cache_data(ttl=10)
def tickers(ms):
    out=[]
    for i in range(0,len(ms),50):
        r=requests.get(API+"/v1/ticker",params={"markets":",".join(ms[i:i+50])},timeout=12); r.raise_for_status()
        out.extend(r.json())
    return out

@st.cache_data(ttl=40)
def candles(m):
    r=requests.get(API+"/v1/candles/minutes/5",params={"market":m,"count":30},timeout=12); r.raise_for_status()
    return r.json()

def score(m):
    try:
        d=pd.DataFrame(candles(m)[::-1])
        if len(d)<22:return None
        close=pd.to_numeric(d.trade_price); vol=pd.to_numeric(d.candle_acc_trade_volume)
        last=float(close.iloc[-1]); ma5=float(close.tail(5).mean()); ma20=float(close.tail(20).mean())
        avg=float(vol.tail(20).iloc[:-1].mean()); vr=float(vol.iloc[-1]/avg) if avg>0 else 0
        ch=(last/float(close.iloc[-2])-1)*100
        if ma5<=ma20 or last<=ma5 or vr<1.5 or ch>2.5:return None
        return (vr*2+max(ch,0)+(ma5/ma20-1)*100,m)
    except Exception:return None

def cycle(cfg, tm, all_t):
    a=acct()
    if a["day"]!=date.today().isoformat():
        update_acct(day=date.today().isoformat(),day_pnl=0,streak=0); a=acct()
    # Manage exits regardless of pause state.
    for p in positions():
        if p["market"] not in tm: continue
        price=float(tm[p["market"]]["trade_price"]); ret=price/p["entry"]-1
        if ret>=p["tp"]/100 or ret<=-p["sl"]/100:
            pnl=price*p["qty"]-p["cost"]; a=acct()
            update_acct(cash=a["cash"]+price*p["qty"],realized=a["realized"]+pnl,
                        day_pnl=a["day_pnl"]+pnl,streak=0 if pnl>=0 else a["streak"]+1)
            log(p["market"],"모의매도",price,p["qty"],pnl,ret*100,"익절/손절 조건")
            with db() as c:c.execute("DELETE FROM positions WHERE market=?",(p["market"],))
    if not cfg["running"]: return
    a=acct()
    if a["day_pnl"]<=-abs(cfg["daily_stop"]) or a["streak"]>=cfg["loss_streak_stop"]:return
    held={p["market"] for p in positions()}
    if len(held)>=cfg["max_positions"]:return
    if cfg["mode"]=="직접 선정": scan=cfg["coins"]
    else:
        scan=[x["market"] for x in sorted(all_t,key=lambda x:float(x.get("acc_trade_price_24h",0) or 0),reverse=True)[:30]]
    picks=[score(m) for m in scan if m not in held and m in tm]
    picks=sorted([x for x in picks if x],reverse=True)
    for _,m in picks:
        held={p["market"] for p in positions()}
        if len(held)>=cfg["max_positions"]:break
        a=acct(); used=sum(p["cost"] for p in positions())
        amount=min(cfg["order"],a["cash"],max(0,cfg["budget"]-used))
        if amount<5000:break
        price=float(tm[m]["trade_price"]); qty=amount/price
        update_acct(cash=a["cash"]-amount)
        with db() as c:
            c.execute("INSERT OR REPLACE INTO positions VALUES(?,?,?,?,?,?,?)",
                      (m,qty,price,amount,cfg["tp"],cfg["sl"],datetime.now().isoformat()))
        log(m,"모의매수",price,qty,memo="전략 조건 충족")

init()
cfg=settings()
st.title("📈 Bithumb Auto Trader v2")
st.caption("스마트폰 설정형 · SQLite 저장 · 모의매매 전용")
with st.sidebar:
    st.header("매매 설정")
    try: choices=markets()
    except Exception: choices=["KRW-BTC","KRW-ETH","KRW-XRP","KRW-SOL","KRW-DOGE"]
    with st.form("settings"):
        budget=st.number_input("총 투자 한도(원)",50000,100000000,int(cfg["budget"]),step=50000)
        order=st.number_input("1회 매수금액(원)",5000,100000000,int(cfg["order"]),step=5000)
        maxp=st.selectbox("최대 동시 보유", [1,2,3,4,5],index=[1,2,3,4,5].index(cfg["max_positions"]))
        mode=st.radio("종목 선정",["자동 선정","직접 선정"],index=0 if cfg["mode"]=="자동 선정" else 1)
        default=[m for m in cfg["coins"] if m in choices] or choices[:2]
        coins=st.multiselect("직접 선택할 원화마켓",choices,default=default,disabled=mode!="직접 선정")
        tp=st.number_input("익절률(%)",0.1,20.0,float(cfg["tp"]),step=0.1)
        sl=st.number_input("손절률(%)",0.1,20.0,float(cfg["sl"]),step=0.1)
        daily=st.number_input("일일 손실 중단 한도(원)",1000,10000000,int(cfg["daily_stop"]),step=1000)
        streak=st.selectbox("연속 손실 중단 횟수",[2,3,4,5,10],index=[2,3,4,5,10].index(cfg["loss_streak_stop"]))
        submitted=st.form_submit_button("설정 저장",use_container_width=True)
    if submitted:
        if order>budget: st.error("1회 매수금액은 총 투자 한도 이하여야 합니다.")
        elif mode=="직접 선정" and not coins: st.error("직접 선정할 코인을 한 개 이상 고르세요.")
        else:
            cfg.update(budget=int(budget),order=int(order),max_positions=maxp,mode=mode,coins=coins,tp=tp,sl=sl,daily_stop=int(daily),loss_streak_stop=streak)
            save_settings(cfg); st.success("설정 저장 완료. 기존 보유분은 진입 당시 익절/손절 기준을 유지합니다."); st.rerun()
    cfg=settings()
    st.divider(); st.header("자동매매 제어")
    if cfg["running"]:
        st.success("모의매매 시작 상태")
        if st.button("신규 매수 일시 중지",use_container_width=True):
            cfg["running"]=False;save_settings(cfg);st.rerun()
    else:
        st.warning("모의매매 중지 상태")
        if st.button("모의 자동매매 시작",type="primary",use_container_width=True):
            cfg["running"]=True;save_settings(cfg);st.rerun()
    if st.button("긴급 정지",use_container_width=True):
        cfg["running"]=False;save_settings(cfg);st.warning("신규 매수를 중단했습니다. 기존 보유분의 익절/손절 감시는 계속합니다.");st.rerun()

try:
    ms=markets(); ts=tickers(ms); tm={x["market"]:x for x in ts}
except Exception as e:
    st.error(f"빗썸 공개 시세 조회 오류: {e}");st.stop()
cfg=settings();cycle(cfg,tm,ts);a=acct();ps=positions()
unreal=0; invested=0
for p in ps:
    price=float(tm.get(p["market"],{}).get("trade_price",p["entry"]))
    unreal+=(price-p["entry"])*p["qty"];invested+=p["cost"]
c1,c2,c3,c4=st.columns(4)
c1.metric("모의 현금",f"{a['cash']:,.0f}원");c2.metric("보유 종목",f"{len(ps)}/{cfg['max_positions']}")
c3.metric("실현 손익",f"{a['realized']:,.0f}원");c4.metric("평가 손익",f"{unreal:,.0f}원")
st.subheader("현재 설정")
st.write(f"총 한도 {cfg['budget']:,}원 · 1회 매수 {cfg['order']:,}원 · {cfg['mode']} · 익절 +{cfg['tp']}% · 손절 -{cfg['sl']}%")
st.caption(f"투입 원금 {invested:,.0f}원 · 오늘 실현손익 {a['day_pnl']:,.0f}원 · 연속 손실 {a['streak']}회")
st.subheader("보유 종목")
rows=[]
for p in ps:
    price=float(tm.get(p["market"],{}).get("trade_price",p["entry"]))
    rows.append({"코인":p["market"],"매수가":p["entry"],"현재가":price,"투입금":p["cost"],
                 "평가손익":(price-p["entry"])*p["qty"],"수익률(%)":(price/p["entry"]-1)*100,
                 "진입시 익절(%)":p["tp"],"진입시 손절(%)":p["sl"]})
if rows:st.dataframe(pd.DataFrame(rows),use_container_width=True,hide_index=True)
else:st.info("모의 보유 종목이 없습니다.")
st.subheader("최근 거래 내역")
with db() as con: hist=[dict(x) for x in con.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 100")]
if hist:
    df=pd.DataFrame(hist).rename(columns={"at":"시간","market":"코인","side":"구분","price":"가격","qty":"수량","pnl":"손익","pct":"수익률(%)","memo":"메모"})
    st.dataframe(df[["시간","코인","구분","가격","수량","손익","수익률(%)","메모"]],use_container_width=True,hide_index=True)
else:st.write("거래 내역이 없습니다.")
st.warning("모의매매 전용입니다. 실제 빗썸 주문은 전송하지 않습니다. 전략 수익성은 검증되지 않았으며 수수료·스프레드·슬리피지를 완전히 반영하지 않습니다.")
st.caption("설정/거래기록은 SQLite에 저장됩니다. Streamlit 무료 클라우드의 로컬 파일은 재배포나 인스턴스 교체 시 영구 보존이 보장되지 않습니다. 24시간 자동 실행 서버로 사용하지 마세요.")
