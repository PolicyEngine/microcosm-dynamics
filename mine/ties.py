import math, warnings
from fractions import Fraction as F
import numpy as np, pandas as pd
from populace_dynamics.income_resources.rank_ageing import *
def R(name="w",draw="d",year=2022,index=None): return RankedAmount(name,draw,year,index or {2022:1,2030:1})
def f(s,**k): return fit_ranks(s,**{**dict(key="id",amounts=(R(),),totals={},min_known=1),**k})
# A: equal weights w, n units in A and m in B: does an exact tie stay one?
bad=tot=0; ex=[]
rng=np.random.default_rng(3)
for w in (0.1,0.3,1234.1,0.7,1/3):
    for n in (3,5,7,9,15):
        for m in (n*2, n*6, n*10):
            s=pd.DataFrame({"id":range(n+m),"group":["A"]*n+["B"]*m,"weight":w,"w":range(1,n+m+1),"d":.5})
            r=f(s); ra=r.ranks["rank"].to_numpy()[:n]; sh=r.cross_section["share_at_or_below"].to_numpy()[n:]
            for i in range(n):
                want=F(2*i+1,2*n)*m   # position in B
                if want.denominator==1:
                    tot+=1; got=np.searchsorted(sh,ra[i])
                    if got!=want-1:
                        bad+=1; ex.append((w,n,m,i,int(want)-1,int(got)))
print("ties",tot,"broken",bad,ex[:8])
# B: key types
s=pd.DataFrame({"id":[1,2,3],"group":["A"]*3,"weight":1.0,"w":[1.,2,3],"d":[.1,.2,.3]})
def st(a,b):
    r=f(s.assign(id=a)); l=pd.DataFrame({"id":b,"group":"A","weight":1.0,"changed":False})
    try: return age_amounts(r,l,2022).amounts["w_state"].tolist()
    except Exception as e: return type(e).__name__+": "+str(e)[:80]
i=pd.Series([1,2,3]); t=pd.Series(["1","2","3"])
for n,a,b in (("int64/Int64",i,i.astype("Int64")),("Int64/int64",i.astype("Int64"),i),("int64/float",i,i.astype(float)),("int64/int32",i,i.astype("int32")),("int64/object",i,i.astype(object)),("uint8/int64",i.astype("uint8"),i),
  ("str/object",t,t.astype(object)),("object/str",t.astype(object),t),("str/cat",t,t.astype("category")),("cat/str",t.astype("category"),t),("string/str",t.astype("string"),t),("int/str",i,t)):
    print(n, st(a,b))
# group types
for g in (pd.Series(["A","A","B"]).astype("category"), pd.Series(["A","A","B"]).astype("string"), pd.Series([1,1,2])):
    r=f(s.assign(group=g)); l=pd.DataFrame({"id":[1,2,3],"group":g.astype(object),"weight":1.0,"changed":pd.array([False]*3,dtype="boolean")})
    print(g.dtype, age_amounts(r,l,2022).amounts["w"].tolist())
print(f(s.assign(w=pd.array([0,None,5],dtype="Int64"))).ranks)
for bigw in ([1e308]*3,):
    try: f(s.assign(weight=bigw))
    except Exception as e: print(type(e).__name__, e)
