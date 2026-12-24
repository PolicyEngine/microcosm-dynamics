import numpy as np
from statistics import NormalDist
ND=NormalDist()
Y0=1951; YR=np.arange(1951,2007); T=len(YR)
AWI=np.array([2799.16,2973.32,3139.44,3155.64,3301.44,3532.36,3641.72,3673.80,3855.80,4007.12,4086.76,4291.40,4396.64,4576.32,4658.72,4938.36,5213.44,5571.76,5893.76,6186.24,6497.08,7133.80,7580.16,8030.76,8630.92,9226.48,9779.44,10556.03,11479.46,12513.46,13773.10,14531.34,15239.24,16135.07,16822.51,17321.82,18426.51,19334.04,20099.55,21027.98,21811.60,22935.42,23132.67,23753.53,24705.66,25913.90,27426.00,28861.44,30469.84,32154.82,32921.92,33252.09,34064.95,35648.55,36952.94,38651.41])
TM=np.array([3600]*4+[4200]*4+[4800]*7+[6600]*2+[7800]*4+[9000,10800,13200,14100,15300,16500,17700,22900,25900,29700,32400,35700,37800,39600,42000,43800,45000,48000,51300,53400,55500,57600,60600,61200,62700,65400,68400,72600,76200,80400,84900,87000,87900,90000,94200.])
QC=np.array([50]*27+[250,260,290,310,340,370,390,410,440,460,470,500,520,540,570,590,620,630,640,670,700,740,780,830,870,890,900,920,970.])
assert len(AWI)==len(TM)==len(QC)==T
A06=AWI[-1]; CAP=(TM/AWI).astype(np.float32); QR=(QC/AWI).astype(np.float32)
GROUPS=['M30','M50','W30','W50']; LAWS=['A','B','C']
STAT=['P10','P25','P50','P75','P90','YrsOut','AtMax','QC40','rT35','r04','r02','r96']
LIM=np.array([.10]*5+[1,.05,.05]+[.10]*4)
LP={ # sd alpha, rho, stationary sd z (or start->growth), sd eps ; types: share, exit, entry
'A':dict(sa=.65,rho=.97,sz=.35,se=.20,ty=[(.62,.012,.35),(.27,.07,.16),(.11,.22,.09)],arr=0.),
'B':dict(sa=.35,rho=.85,sz=.50,se=.40,ty=[(.50,.05,.50),(.35,.11,.42),(.15,.24,.30)],arr=0.),
'C':dict(sa=.30,rho=.985,sz=.75,se=.28,ty=[(.70,.030,.14),(.20,.05,.11),(.10,.12,.09)],arr=.10)}
def pop(law,g,n,rng):
    """general population of a group: n people, birth years uniform over the 20"""
    p=LP[law]; w=g[0]=='W'; old=g[1]=='5'
    b=rng.integers(1937 if old else 1957,1957 if old else 1977,n)
    sh=np.array([t[0] for t in p['ty']]); 
    if w: sh=sh*np.array([.85,1.25,1.3]); sh/=sh.sum()
    ty=rng.choice(3,n,p=sh); ex=np.array([t[1] for t in p['ty']])[ty]; en=np.array([t[2] for t in p['ty']])[ty]
    al=(rng.standard_normal(n)*p['sa']+np.array([.08,-.10,-.45])[ty]).astype(np.float32)
    arr=np.where(rng.random(n)<p['arr'],rng.integers(20,46,n),0)
    Z=np.zeros((n,T),np.float32); U=np.zeros((n,T),np.float32); PR=np.zeros((n,T),np.float32); P=np.zeros((n,T),bool); E=np.zeros((n,T),np.float32)
    z=np.zeros(n); q=np.zeros(n,bool); mu=(-.42 if old else -.28) if w else .06
    s0=.45 if law=='C' else p['sz']; sin=np.sqrt(1-p['rho']**2)*p['sz']
    for t in range(T):
        a=YR[t]-b; st=a==16
        z=np.where(st,rng.standard_normal(n)*s0,p['rho']*z+sin*rng.standard_normal(n))
        X=ex.copy(); N=en.copy()
        yng=a<22; X=np.where(yng,np.maximum(X,.22),X); N=np.where(yng,np.maximum(N,.33),N)
        if w:
            k=(a>=22)&(a<36); X=np.where(k,X*(2.6 if old else 1.7)+(.04 if old else .015),X); N=np.where(k,N*(.5 if old else .75),N)
        o=a>=58; X=np.where(o,X+.05,X); N=np.where(o,N*.5,N)
        u=rng.random(n); prev=q
        q=np.where(st,u<.35,np.where(q,u>=X,u<N)); q&=(a>=16)&(a>=arr)
        prof=np.where(a<45,-1.0*((45-np.minimum(a,45))/25.)**2-.07*np.maximum(22-a,0),-.004*np.maximum(a-55,0)**1.0)
        l=mu+prof+al+z+rng.standard_normal(n)*p['se']-.6*(q&~prev)
        e=np.exp(l); e=np.maximum(e,.004)
        U[:,t]=np.where(q,e,0); PR[:,t]=prof; E[:,t]=np.where(q,np.minimum(e,CAP[t]),0); Z[:,t]=z; P[:,t]=q
    return dict(b=b,E=E,Z=Z,P=P,al=al,ty=ty,arr=arr,U=U,PR=PR)
def balance(b,ok,k,rng):
    """indices: k people from each birth year among ok, sorted by birth year"""
    out=[]
    for y in range(b.min(),b.max()+1):
        i=np.flatnonzero(ok&(b==y)); out.append(rng.permutation(i)[:k]); assert len(out[-1])==k,(y,len(out[-1]))
    return np.concatenate(out)
AW35=A06/35/12
def summ(E,b):
    """per-person summaries of years through 2005, so that 2006 can be the scored person's own"""
    H=E[:,:T-1]; S=np.partition(H,(T-1-35,T-1-34),axis=1) if True else None
    v35=S[:,T-1-35]; s34=S[:,T-1-34:].sum(1)
    a=YR[None,:T-1]-b[:,None]
    pos=H>0
    return dict(s34=s34,v35=v35,out=((~pos)&(a>=22)).sum(1).astype(np.float32),npos=pos.sum(1).astype(np.float32),
      nmax=(H>=CAP[None,:T-1]*.99999).sum(1).astype(np.float32),qc=np.minimum(4,np.floor(H/QR[None,:T-1]+1e-4)).sum(1).astype(np.float32),
      e04=E[:,T-3],e02=E[:,T-5],e96=E[:,T-11])
def pia(aime): 
    a=np.floor(aime); return .9*np.minimum(a,656)+.32*np.clip(a-656,0,3955-656)+.15*np.maximum(a-3955,0)
def T35(s,e06): return (s['s34']+np.maximum(s['v35'],e06))/35
def arank(key):
    o=np.argsort(key,kind='stable'); k=key[o]; st=np.r_[True,k[1:]!=k[:-1]]; g=np.cumsum(st)-1
    f=np.flatnonzero(st); l=np.r_[f[1:],len(k)]; r=np.empty(len(k)); r[o]=((f+l-1)/2.)[g]; return r
def spear(x,y,rep,R,mask=None):
    if mask is not None: x=x[mask];y=y[mask];rep=rep[mask]
    x=x.astype(float); y=y.astype(float); rx=arank(rep*1e3+x); ry=arank(rep*1e3+y)
    c=np.bincount(rep,minlength=R); mx=np.bincount(rep,rx,R)/c; my=np.bincount(rep,ry,R)/c
    rx-=mx[rep]; ry-=my[rep]
    return np.bincount(rep,rx*ry,R)/np.sqrt(np.bincount(rep,rx*rx,R)*np.bincount(rep,ry*ry,R))
PQ=np.array([.10,.25,.50,.75,.90])
def stat12(s,e06,R):
    """arrays flat of length R*n; returns (R,12), with percentiles as logs"""
    n=len(e06)//R; rep=np.repeat(np.arange(R),n); t=T35(s,e06)
    L=np.log(np.maximum(pia(t*A06/12),1.)).reshape(R,n); L=np.sort(L,1)
    h=PQ*(n-1); i=h.astype(int); f=h-i; q=L[:,i]*(1-f)+L[:,np.minimum(i+1,n-1)]*f
    at=(s['nmax']+(e06>=CAP[-1]*.99999))/(s['npos']+(e06>0))
    out=np.empty((R,12)); out[:,:5]=q
    out[:,5]=s['out'].reshape(R,n).mean(1); out[:,6]=at.reshape(R,n).mean(1)
    q6=np.minimum(4,np.floor(e06/QR[-1]+1e-4)); out[:,7]=((s['qc']+q6)>=40).reshape(R,n).mean(1)
    out[:,8]=spear(e06,t,rep,R)
    for j,k in enumerate(('e04','e02','e96')): out[:,9+j]=spear(e06,s[k],rep,R,s[k]>0)
    return out
def take(s,i): return {k:v[i] for k,v in s.items()}
def boot(s,e06,rng,B=400,n=2000):
    i=rng.integers(0,len(e06),B*n); x=stat12(take(s,i),e06[i],B)
    return x.std(0,ddof=1)*np.sqrt(n), np.cov(x.T)*n
def zJ(J): return ND.inv_cdf(1-.025/J)
MS=[300,500,700,1000,1500,2500]; NG=75000
def straw(DE,Dc,Ds,Dp,e06,c,b,rng,k=5,years=None):
    """walk back over recorded years; DE[Ds,yr] donors in cells Dc; Dp unused"""
    n=len(e06); H=np.zeros((n,T),np.float32); H[:,T-1]=e06; cur=e06.astype(float)
    rec=[2006,2004,2002,2000,1998]+list(range(1996,1950,-1)) if years is None else years
    half=k//2
    def key(v,cc):
        u=rng.random(len(v)); return cc*10.+np.where(v>0,v+u*1e-6,-1+.5*u)
    for yn,yp in zip(rec[:-1],rec[1:]):
        jn=yn-Y0; jp=yp-Y0
        if (yp-b).max()<16: break
        dn=DE[Ds,jn].astype(float); kd=key(dn,Dc); o=np.argsort(kd); kd=kd[o]
        ks=key(cur,c); i=np.searchsorted(kd,ks)
        lo=np.searchsorted(kd,c*10.+np.where(cur>0,0,-1)); hi=np.searchsorted(kd,c*10.+np.where(cur>0,8.9,-.5))
        cl=np.searchsorted(kd,c*10.-1); ch=np.searchsorted(kd,c*10.+8.9)
        bad=hi<=lo; lo=np.where(bad,cl,lo); hi=np.where(bad,ch,hi)
        i=np.clip(i+rng.integers(-half,k-half,n),lo,hi-1)
        new=DE[Ds[o[i]],jp].astype(float); new[(yp-b)<16]=0; new=np.minimum(new,CAP[jp])
        H[:,jp]=new
        for jm in range(jp+1,jn):
            f=rng.random(n)<.5; H[:,jm]=np.minimum(np.where(f,new,cur),CAP[jm])
        cur=new
    return H
