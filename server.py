import json, time, random, secrets, threading, socket, os, pathlib
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
ROOT=pathlib.Path(__file__).resolve().parent
BANK=json.loads((ROOT/'questions.json').read_text(encoding='utf-8'))
ROOMS={}; LOCK=threading.RLock()
LEVELS=['الانطلاق','الصعود','التميّز','المواجهة','القمة']
def token(): return secrets.token_urlsafe(24)
def finish(r):
    if r['phase']!='question': return
    r['phase']='reveal'
    q=r['questions'][r['index']]
    for p in r['players'].values():
        a=p.get('answer'); p['earned']=0
        if a is not None and a['choice']==q['correct']:
            p['earned']=q['level']*100+round(50*a['left']/r['seconds']); p['score']+=p['earned']
def tick(r):
    if r['phase']=='question' and time.time()>=r['deadline']: finish(r)
def state(r,t):
    tick(r); host=t==r['host']; p=r['players'].get(t); phase=r['phase']; q=None
    if phase in ('question','reveal'):
        src=r['questions'][r['index']]; q={k:src[k] for k in ('level','category','text','options')}
        if phase=='reveal': q.update(correct=src['correct'],explanation=src['explanation'])
    players=sorted([{'name':v['name'],'score':v['score'],'earned':v.get('earned',0)} for v in r['players'].values()],key=lambda x:-x['score'])
    return dict(code=r['code'],phase=phase,host=host,me=({'name':p['name'],'score':p['score'],'answer':p['answer']['choice'] if p.get('answer') else None,'earned':p.get('earned',0)} if p else None),players=players,answered=sum(v.get('answer') is not None for v in r['players'].values()),count=len(players),number=r['index']+1,total=len(r['questions']),remaining=max(0,r['deadline']-time.time()) if phase=='question' else 0,seconds=r['seconds'],question=q)
def room(code):
    r=ROOMS.get(str(code).strip());
    if not r: raise ValueError('رمز المسابقة غير صحيح أو انتهت الجلسة.')
    tick(r); return r
def start_question(r):
    r['index']+=1
    if r['index']>=len(r['questions']): r['phase']='final'; return
    for p in r['players'].values(): p.update(answer=None,earned=0)
    r['phase']='question'; r['deadline']=time.time()+r['seconds']
class Handler(BaseHTTPRequestHandler):
    def reply(self,data,status=200):
        raw=json.dumps(data,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        u=urlparse(self.path)
        if u.path in ('/','/host','/play','/tv'):
            raw=(ROOT/'index.html').read_bytes(); self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(raw); return
        if u.path=='/api/state':
            a=parse_qs(u.query)
            try:
                with LOCK: self.reply(state(room(a.get('code',[''])[0]),a.get('token',[''])[0]))
            except ValueError as e: self.reply({'error':str(e)},404)
            return
        self.send_error(404)
    def do_POST(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if n>16384: raise ValueError('الطلب كبير جدًا.')
            d=json.loads(self.rfile.read(n)); action=urlparse(self.path).path.split('/')[-1]
            with LOCK:
                if action=='create':
                    seconds=int(d.get('seconds',30)); rounds=int(d.get('rounds',10))
                    if seconds not in (15,20,30,45,60) or rounds not in (5,10,20,40): raise ValueError('إعدادات غير صالحة.')
                    code=str(random.randrange(100000,1000000))
                    while code in ROOMS: code=str(random.randrange(100000,1000000))
                    qs=[]
                    for level in range(1,6):
                        for a in random.sample([x for x in BANK if x[0]==level],rounds//5):
                            opts=[a[3]]+a[4]; random.shuffle(opts); qs.append(dict(level=level,category=a[1],text=a[2],options=opts,correct=opts.index(a[3]),explanation=a[5]))
                    t=token(); ROOMS[code]=dict(code=code,host=t,players={},phase='lobby',questions=qs,index=-1,seconds=seconds,deadline=0); self.reply({'code':code,'token':t}); return
                r=room(d.get('code','')); t=d.get('token','')
                if action=='join':
                    if r['phase']!='lobby': raise ValueError('بدأت المسابقة بالفعل.')
                    name=str(d.get('name','')).strip()[:35]
                    if not name: raise ValueError('أدخل اسمك.')
                    if len(r['players'])>=100: raise ValueError('اكتمل عدد المتسابقين.')
                    if any(p['name'].casefold()==name.casefold() for p in r['players'].values()): raise ValueError('الاسم مستخدم، اختر اسمًا مختلفًا.')
                    t=token(); r['players'][t]=dict(name=name,score=0,answer=None,earned=0); self.reply({'code':r['code'],'token':t}); return
                if action=='answer':
                    p=r['players'].get(t)
                    if not p: raise ValueError('انضم أولًا.')
                    if r['phase']!='question' or d.get('number')!=r['index']+1: raise ValueError('انتهى وقت السؤال.')
                    if p['answer'] is not None: raise ValueError('تم تسجيل إجابتك مسبقًا.')
                    c=d.get('choice')
                    if type(c)!=int or not 0<=c<4: raise ValueError('اختيار غير صالح.')
                    p['answer']=dict(choice=c,left=max(0,r['deadline']-time.time())); self.reply({'ok':True}); return
                if t!=r['host']: raise ValueError('هذه الصلاحية للمقدّم فقط.')
                if action=='start' and r['phase']=='lobby':
                    if not r['players']: raise ValueError('انتظر انضمام متسابق واحد على الأقل.')
                    start_question(r)
                elif action=='reveal' and r['phase']=='question': finish(r)
                elif action=='next' and r['phase']=='reveal': start_question(r)
                else: raise ValueError('الإجراء غير متاح الآن.')
                self.reply({'ok':True})
        except (ValueError,TypeError,KeyError,IndexError) as e: self.reply({'error':str(e)},400)
    def log_message(self,*args): pass
if __name__=='__main__':
    port=int(os.environ.get('PORT','8000'))
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('192.0.2.1',80)); ip=s.getsockname()[0]; s.close()
    except OSError: ip='127.0.0.1'
    print(f'المقدم / Host: http://{ip}:{port}/host\nPhones / TV: http://{ip}:{port}\nKeep this window open.',flush=True)
    ThreadingHTTPServer(('0.0.0.0',port),Handler).serve_forever()
