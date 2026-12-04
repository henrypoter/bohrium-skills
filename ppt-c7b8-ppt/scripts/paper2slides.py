#!/usr/bin/env python3
'paper2slides.py v3 — 论文→学术PPT管线（仅标准库 + python-pptx，环境预装）。\n子命令：scaffold | lint | build | render | gain | selftest\nv2：母版/版式/theme 白名单 XML diff 门禁；定量溢出估算 + 字号阶梯/截断移备注；\n证据映射写入讲稿备注；渲染后定量溢出审计 + PDF页数==幻灯片数 + 逐页PNG非空回归；\nselftest 正向+变异夹具（零外部依赖）。先写诚实 partial result.json，再增量改进。\nv3 新增（纯标准库机检）：lint —— 叙事弧顺序/备注与页面分离/证据完整；给原文时再验\n逐字引文命中、Fig./Table/Sec. 编号真实存在、页面数值逐字可回溯（真算不编造）；\ngain —— 同输入同权限基线对照指标提取与差值计算，回写 result.json[gain]。\n'
_AG='audit_overflow'
_AF='checklist_report.json'
_AE='python-pptx default'
_AD='deck.pptx'
_AC='no_template'
_AB='_contract_keys'
_AA='notes_slides'
_A9='title_shrink'
_A8='font_shrink'
_A7='title_overflow_residual'
_A6='master_guard_violation'
_A5='bullet_chars'
_A4='title_chars'
_A3='soffice'
_A2='master_guard'
_A1='section'
_A0='entries'
_z='template'
_y='evidence_map'
_x='claim'
_w='text_truncate'
_v='placeholder_missing'
_u='slide_chars'
_t='bullets_per_slide'
_s='all'
_r='failed'
_q='result.json'
_p='render'
_o='max_slides'
_n='render_record'
_m='editable_deck'
_l='violations'
_k='check'
_j='ok'
_i='content'
_h='time'
_g='verified_open'
_f='partial'
_e='meta'
_d='path'
_c='deliverables'
_b='case_id'
_a='kind'
_Z='png_all_nonempty'
_Y='uncertainty'
_X='type'
_W='detail'
_V='tool_chain'
_U='changes'
_T='warnings'
_S='source'
_R='note'
_Q='ref'
_P='level'
_O='bullets'
_N='pdf_pages'
_M='notes'
_L='pdf'
_K='slides'
_J='evidence'
_I='text'
_H='action'
_G='slide'
_F=True
_E=False
_D='pass'
_C='status'
_B='title'
_A=None
import json,os,shutil,subprocess,sys,datetime,zipfile,math,xml.etree.ElementTree as ET
try:from pptx import Presentation;from pptx.util import Pt,Emu
except ImportError:Presentation=Pt=Emu=_A
LIMITS={_A4:32,_t:6,_A5:60,_u:320}
FLOOR,TFLOOR,BODY_PT=12,18,18
PROT='ppt/slideMasters/','ppt/slideLayouts/','ppt/theme/'
NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main','p':'http://schemas.openxmlformats.org/presentationml/2006/main'}
MM=36000
TTL={'TITLE','CENTER_TITLE'}
BODY={'BODY','OBJECT','SUBTITLE'}
DEGR=_v,_w,_A6,_A7,'overflow_residual'
def now():return datetime.datetime.now().isoformat(timespec='seconds')
def load_json(p):
	with open(p,encoding='utf-8')as A:return json.load(A)
def save_json(p,obj):
	with open(p,'w',encoding='utf-8')as A:json.dump(obj,A,ensure_ascii=_E,indent=1)
def logc(C,sid,action,detail):C.append({_G:sid,_H:action,_W:detail})
def norm_b(bullets):
	B=[]
	for A in bullets or[]:
		if isinstance(A,str):B.append({_I:A,_P:0})
		elif isinstance(A,dict):B.append({_I:A.get(_I,''),_P:min(A.get(_P,0),4)})
	return B
def est_h(bullets,pt,w_mm):
	'估算渲染行高（pt）：CJK≈1em、拉丁≈0.55em；仅作预算，不以渲染替代目检。';C,A=w_mm/.3528,.0
	for B in bullets:D=sum(1. if ord(A)>11903 else .55 for A in B.get(_I,''));E=C*max(.55,1-.06*B.get(_P,0));A+=max(1,math.ceil(D*pt/E))*pt*1.32+pt*.28
	return A
def ph_by_type(slide,types):
	for A in slide.placeholders:
		if str(A.placeholder_format.type).split(' ')[0]in types:return A
def protected_parts(path):B=zipfile.ZipFile(path);return{A:B.read(A)for A in B.namelist()if A.startswith(PROT)and A.endswith('.xml')}
def guard_check(before,deck):
	B=before;A=protected_parts(deck)
	def D(a,b):
		try:return ET.tostring(ET.fromstring(a))==ET.tostring(ET.fromstring(b))
		except Exception:return _E
	C=[B for(B,C)in B.items()if B not in A or A[B]!=C and not D(C,A[B])];return{'checked_parts':len(B),_l:sorted(C),'added_parts':sorted(A for A in A if A not in B),_D:not C}
def fit_body(bullets,w_mm,h_mm,pt,C,sid):
	F=w_mm;B=bullets;G,A=h_mm/.3528,pt
	while A>FLOOR and est_h(B,A,F)>G:A-=2
	if est_h(B,A,F)<=G:
		if A<pt:logc(C,sid,_A8,'正文%dpt→%dpt(下限%d)'%(pt,A,FLOOR))
		return B,[],A
	D,E=[],[]
	for H in B:(D if est_h(D+[H],FLOOR,F)<=G else E).append(H)
	if E:D.append({_I:'……（其余要点见备注）',_P:0});logc(C,sid,_w,'%d条要点溢出移入备注'%len(E))
	return D,E,FLOOR
def fit_title(slide,ph,C,sid):
	B=ph;E=32
	try:
		D=slide.slide_layout.slide_master.element.find('.//p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr',NS)
		if D is not _A and D.get('sz'):E=int(D.get('sz'))/100
	except Exception:0
	F=B.width/MM if B.width else 240;G=(B.height/MM if B.height else 25)/.3528;H=[{_I:B.text_frame.text,_P:0}];A=E
	while A>TFLOOR and est_h(H,A,F)>G:A-=2
	if A<E:
		for I in B.text_frame.paragraphs:
			for D in I.runs:D.font.size=Pt(A)
		logc(C,sid,_A9,'标题%gpt→%gpt(下限%d)'%(E,A,TFLOOR))
	if est_h(H,A,F)>G:logc(C,sid,_A7,'标题至下限仍超长')
def fill_body(ph,bullets,pt):
	A=ph.text_frame;A.word_wrap=_F;A.clear()
	for(D,C)in enumerate(bullets):
		B=A.paragraphs[0]if D==0 else A.add_paragraph();B.text=C.get(_I,'');B.level=min(C.get(_P,0),4)
		for E in B.runs:E.font.size=Pt(pt)
def notes_text(ps):
	B=[ps.get(_M,'').strip()or'(无讲稿)']
	if ps.get(_J):
		B.append('[页级证据映射]')
		for A in ps[_J]:
			C='• %s ← %s:%s'%(A.get(_x)or ps.get(_B,''),A.get(_X,''),A.get(_Q,''))
			if A.get(_R):C+='（%s）'%A[_R]
			if A.get(_S):C+='｜原文: %s'%A[_S]
			B.append(C)
	return'\n'.join(B)
def set_notes(slide,ps,moved):
	B=moved;A=ps.get(_M,'')or''
	if B:A=(A+'\n[溢出移入的要点]\n'+'\n'.join('• '+A[_I]for A in B)).strip()
	C=dict(ps);C[_M]=A;slide.notes_slide.notes_text_frame.text=notes_text(C)
def add_footer(slide,idx,total,title,prs):
	B=slide;A=prs
	if idx==1:return
	C=B.shapes.add_textbox(Emu(int(A.slide_width*.03)),Emu(int(A.slide_height-400000)),Emu(int(A.slide_width*.6)),Emu(350000));C.text_frame.text=title;D=B.shapes.add_textbox(Emu(int(A.slide_width*.88)),Emu(int(A.slide_height-400000)),Emu(int(A.slide_width*.09)),Emu(350000));D.text_frame.text='%d / %d'%(idx,total)
def pick_layout(prs,keywords):
	B=prs
	for A in B.slide_layouts:
		C=(A.name or'').lower()
		if any(A in C for A in keywords):return A
	for A in B.slide_layouts:
		D={A.placeholder_format.type for A in A.placeholders}
		if len(D)>=2:return A
	return B.slide_layouts[min(1,len(B.slide_layouts)-1)]
def new_result(case_path=_A):
	F='sources';D=case_path;A={_b:'unknown',_C:_f,_c:{_m:{_d:_A,_K:0,_AA:0,_z:_A,'editable':_F},_y:{_d:_A,_A0:[]},_n:{_L:_A,'pngs':[],_V:[],_g:_E,_C:'pending',_N:_A,_Z:_E}},F:[],_Y:[],_T:[],_U:[]}
	if D and os.path.exists(D):
		try:
			B=load_json(D);A[_b]=B.get(_b)or B.get('id')or A[_b]
			for C in('paper','material','materials',_L):
				if C in B:A[F].append({'key':C,'value':B[C]})
			E=B.get('output_contract')
			if isinstance(E,dict):
				for(C,G)in E.items():A.setdefault(C,G)
				A[_AB]=list(E.keys())
		except Exception as H:A[_Y].append('case.json parse failed: %s'%H)
	A[_U].append({_h:now(),_H:'init',_W:'result.json initialized (honest partial)'});return A
def check_density(plan,result):
	B=result;E=plan.get(_e,{}).get(_o);D=plan.get(_K,[])
	if E and len(D)>int(E):B[_T].append('slide count %d exceeds limit %s; merged extras to appendix'%(len(D),E))
	for(C,A)in enumerate(D,1):
		G=len(A.get(_B,''))+sum(len(A if isinstance(A,str)else A.get(_I,''))for A in A.get(_O,[]))
		if len(A.get(_B,''))>LIMITS[_A4]:B[_T].append('slide %d title too long (%d chars)'%(C,len(A[_B])))
		I=len(A.get(_O,[]))
		if I>LIMITS[_t]:B[_T].append('slide %d has >%d bullets'%(C,LIMITS[_t]))
		for F in A.get(_O,[]):
			H=F if isinstance(F,str)else F.get(_I,'')
			if len(H)>LIMITS[_A5]:B[_T].append('slide %d bullet too long: %.20s...'%(C,H))
		if G>LIMITS[_u]:B[_T].append('slide %d density %d chars > %d'%(C,G,LIMITS[_u]))
		for J in A.get(_J,[]):
			if not J.get(_Q):B[_Y].append('slide %d evidence missing ref (页级证据定位空缺)'%C)
	return D
def fill_contract(result,res_path):
	A=result;G=A.pop(_AB,[]);C=A[_c];E=C[_m].get(_d);F=C[_y].get(_d);H=C[_n].get(_L)
	for B in G:
		D=B.lower()
		if any(A in D for A in('deck','ppt',_G))and E:A[B]=E
		elif any(A in D for A in(_J,'map','trace'))and F:A[B]=F
		elif any(A in D for A in(_p,_L,'preview')):A[B]=H or res_path
		elif A.get(B)is _A or isinstance(A.get(B),str)and not A[B]:A[_Y].append('contract field %s unfilled'%B)
def cmd_scaffold(out):A='<论文题目>';B={_e:{_B:A,'authors':'<作者>','audience':'<听众>','minutes':15,_o:15,'language':'zh'},'storyline':{'problem':'','method':'','key_results':'','limits':''},_K:[{_a:_B,_B:A,_O:[],_M:'<开场30秒>',_J:[{_X:_A1,_Q:'Title/Abstract',_R:'',_S:''}]},{_a:_i,_B:'<一页一个主张（结论式，≤32字）>',_O:['<短语要点≤60字>'],_M:'<讲解备注：过渡/强调点/备询补充，勿复述页面文字>',_J:[{_X:'figure|table|section|page',_Q:'Fig.2',_R:'<图注/单位/条件>',_S:'<章节+原文短句>'}]}]};save_json(out,B);print('scaffold written:',out)
def cmd_build(plan_path,outdir,template=_A,case_path=_A):
	M=outdir;H=template;os.makedirs(M,exist_ok=_F);A=new_result(case_path);N=os.path.join(M,_q);save_json(N,A);O=load_json(plan_path);E=O.get(_K,[]);check_density(O,A);R=O.get(_e,{}).get(_o)
	if R and len(E)>int(R):
		for B in E[int(R):]:B[_B]='[附录] '+B.get(_B,'')
	if Presentation is _A:A[_C]=_r;A[_Y].append('python-pptx unavailable in runtime');save_json(N,A);return 2
	I=bool(H and os.path.exists(H));J=Presentation(H)if I else Presentation()
	if not I:A[_U].append({_h:now(),_H:_AC,_W:'no template provided; used python-pptx default master'})
	Y=protected_parts(H)if I else _A;c=pick_layout(J,[_B]);d=pick_layout(J,[_i,'two','blank']);Z,S,C=0,[],[];e=len(E);f=O.get(_e,{}).get(_B,'')or'学术汇报'
	for(F,B)in enumerate(E,1):
		D=J.slides.add_slide(c if B.get(_a)==_B else d);K=ph_by_type(D,TTL)
		if K is _A:K=D.shapes.title
		if K is not _A:K.text_frame.text=B.get(_B,'')[:120];fit_title(D,K,C,F)
		else:g=D.shapes.add_textbox(Emu(457200),Emu(274320),Emu(8229600),Emu(700000));g.text_frame.text=B.get(_B,'')[:120];logc(C,F,_v,'标题占位符缺失,写入文本框')
		G=ph_by_type(D,BODY);T=norm_b(B.get(_O,[]));P=[]
		if T:
			if G is not _A and G.width and G.height:U,P,V=fit_body(T,G.width/MM,G.height/MM,BODY_PT,C,F);fill_body(G,U,V)
			else:logc(C,F,_v,'正文占位符缺失,写入文本框');U,P,V=fit_body(T,160,90,BODY_PT,C,F);fill_body(D.shapes.add_textbox(Emu(457200),Emu(1600200),Emu(8229600),Emu(4114800)),U,V)
		set_notes(D,B,P)
		if B.get(_M)or P or B.get(_J):Z+=1
		if not I and B.get(_a)!=_B:add_footer(D,F,e,f,J)
		for L in B.get(_J,[]):S.append({_G:F,_x:L.get(_x)or B.get(_B,''),'source_type':L.get(_X,''),'source_ref':L.get(_Q,''),'source_note':L.get(_R,''),_S:L.get(_S,'')})
	Q=os.path.join(M,_AD);J.save(Q);a=os.path.join(M,'evidence_map.json');save_json(a,{_b:A[_b],'generated':now(),_A0:S});b=A[_c];b[_m].update({_d:Q,_K:len(E),_AA:Z,_z:H if I else _AE});b[_y].update({_d:a,_A0:S})
	if Y is not _A:
		W=guard_check(Y,Q);A[_A2]=W
		if not W[_D]:logc(C,_s,_A6,'母版/版式/theme被改动: %s'%', '.join(W[_l]))
	A[_U].append({_h:now(),_H:'built',_W:'deck.pptx + evidence_map.json',_K:len(E)})
	for X in C:A[_U].append({_h:now(),_G:X[_G],_H:X[_H],_W:X[_W]})
	A[_C]=_f if A[_T]or A[_Y]or any(A[_H]in DEGR for A in C)else _j;fill_contract(A,N);save_json(N,A);print('built:',Q,'| slides:',len(E),'| warnings:',len(A[_T]),'| status:',A[_C]);return 0
def overflow_audit(pptx):
	from pptx import Presentation as F;C=[]
	for(G,H)in enumerate(F(pptx).slides,1):
		for A in H.shapes:
			if not(A.has_text_frame and A.width and A.height):continue
			D=[{_I:A.text,_P:A.level}for A in A.text_frame.paragraphs if A.text.strip()];B=[A.font.size.pt for B in A.text_frame.paragraphs for A in B.runs if A.font.size]
			if not D or not B:continue
			E=est_h(D,max(B),A.width/MM)/(A.height/MM/.3528);C.append({_G:G,'shape':A.shape_id,'pt':max(B),_k:'定量溢出:利用率≤100%','utilization':round(E,2),_D:E<=1.})
	return C
def cmd_render(pptx,outdir,result_path=_A):
	H='slide_count';F=result_path;E=pptx;C=outdir;os.makedirs(C,exist_ok=_F);A={_L:_A,'pngs':[],_V:[],_g:_E,_C:'skipped',_N:_A,_Z:_E,H:_A}
	try:from pptx import Presentation as Q;L=len(Q(E).slides);A[_g]=L>0;A[H]=L
	except Exception as I:A[_C]=_r;A[_V].append('reopen pptx failed: %s'%I)
	M=shutil.which(_A3)or shutil.which('libreoffice')
	if M:
		try:
			subprocess.run([M,'--headless','--convert-to',_L,'--outdir',C,E],timeout=240,capture_output=_F);A[_V].append('soffice --convert-to pdf');J=os.path.join(C,os.path.splitext(os.path.basename(E))[0]+'.pdf')
			if os.path.exists(J):
				A[_L]=J;N=shutil.which('pdftoppm')
				if N:R=os.path.join(C,_G);subprocess.run([N,'-png','-r','90',J,R],timeout=240,capture_output=_F);G=sorted(os.path.join(C,A)for A in os.listdir(C)if A.startswith(_G)and A.endswith('.png'));A['pngs']=G;A[_Z]=bool(G)and all(os.path.getsize(A)>1000 for A in G);A[_N]=len(G)if G else _A;A[_V].append('pdftoppm -png -r 90')
				else:A[_V].append('pdftoppm missing; PNG preview skipped')
			A[_C]=_j if A[_L]else _r
		except Exception as I:A[_C]=_r;A[_V].append('soffice error: %s'%I)
	else:A[_V].append('soffice missing; render skipped (honest degradation)')
	O=overflow_audit(E)if A[_g]else[];D=list(O);D.append({_G:_s,_k:'PDF页数==幻灯片数',H:A.get(H),_N:A.get(_N),_D:A.get(_N)==A.get(H)});D.append({_G:_s,_k:'逐页PNG存在且非空',_D:A.get(_Z,_E)});D.append({_G:_s,_k:'源文件可重开=可编辑',_D:A.get(_g,_E)});K=all(A[_D]for A in D);P=os.path.join(C,_AF);save_json(P,{'deck':E,'items':D,'all_pass':K})
	if F and os.path.exists(F):
		B=load_json(F);B[_c][_n]=A;B['checklist']=D;B['checklist_report']=P
		if A[_L]:
			for(S,T)in list(B.items()):
				if T==F:B[S]=A[_L]
		B.setdefault(_U,[]).append({_h:now(),_H:_p,_W:'render check: %s'%A[_C]})
		if A[_C]!=_j or not K:
			B.setdefault(_Y,[]).append('render/checklist not fully verified: %s'%A[_C])
			if B.get(_C)==_j:B[_C]=_f
		save_json(F,B)
	print(json.dumps({_p:A[_C],_N:A.get(_N),_Z:A.get(_Z),'checklist_all_pass':K,_AG:[A for A in O if not A[_D]]},ensure_ascii=_E));return 0
def cmd_selftest(outdir):
	V='tools';L='x';K='name';C='fixtures';A=outdir;os.makedirs(A,exist_ok=_F);from pptx import Presentation as W;B={V:{A:bool(shutil.which(A))for A in(_A3,'pdftoppm')},C:[]};F=os.path.join(A,'_tpl.pptx');W().save(F)
	def D(bullets,title='夹具页',kind=_i):return{_e:{_B:'自测',_o:5},_K:[{_a:kind,_B:title,_O:bullets,_M:'夹具讲稿',_J:[{_X:_A1,_Q:'Sec.1',_R:'夹具',_S:'夹具原文: 本页断言来自自测材料'}]}]}
	def E(name,plan,expect=(),status=_A,png=_E,audit=_E,guard=_E):
		I=status;H=name;J=os.path.join(A,H+'_plan.json');save_json(J,plan);D=os.path.join(A,H);os.makedirs(D,exist_ok=_F);cmd_build(J,D,F,_A);N=os.path.join(D,_AD);cmd_render(N,D,os.path.join(D,_q));G=load_json(os.path.join(D,_q));L={A.get(_H)for A in G[_U]if A.get(_H)};E=[A for A in expect if A not in L]
		if I and G[_C]!=I:E.append('status!='+I)
		if png and B[V][_A3]:
			M=G[_c][_n]
			if not(M.get(_N)==len(plan[_K])and M.get(_Z)):E.append('png_regression')
		if audit:
			O=load_json(os.path.join(D,_AF))
			if any(not A[_D]for A in O['items']if'利用率'in A.get(_k,'')):E.append(_AG)
		if guard and not G.get(_A2,{}).get(_D,_E):E.append(_A2)
		B[C].append({K:H,_D:not E,'fail':E,'actions':sorted(L),_C:G[_C]})
	E('F1_positive',D(['短要点一','短要点二']),status=_j,png=_F,audit=_F,guard=_F);M=D(['溢'*600]);M[_K].append({_a:_i,_B:'截断页',_O:['溢'*1500],_M:'',_J:[{_X:_A1,_Q:'Sec.2',_R:'',_S:'夹具'}]});E('F2_overflow',M,(_A8,_w),status=_f,audit=_F);E('F4_no_evidence_ref',{_e:{_B:L},_K:[{_a:_i,_B:'无证据页',_O:[L],_M:'',_J:[{_X:'figure',_Q:'',_R:''}]}]},status=_f);E('F5_long_title',D([L],title='超长标题'*30),(_A9,));N=os.path.join(A,'F3_notpl_plan.json');save_json(N,D(['要点A']));O=os.path.join(A,'F3_notpl');cmd_build(N,O,_A,_A);G=load_json(os.path.join(O,_q));B[C].append({K:'F3_no_template',_D:G[_c][_m][_z]==_AE and any(A.get(_H)==_AC for A in G[_U]),_C:G[_C]});P=protected_parts(F);X=guard_check(P,F);Q=os.path.join(A,'_tampered.pptx');R,S=zipfile.ZipFile(F),zipfile.ZipFile(Q,'w',zipfile.ZIP_DEFLATED)
	for H in R.infolist():
		I=R.read(H.filename)
		if H.filename.endswith('slideMasters/slideMaster1.xml'):I=I.replace(b'</p:spTree>',b'<tamper/></p:spTree>',1)
		S.writestr(H,I)
	S.close();J=guard_check(P,Q);B[C].append({K:'F6_master_guard',_D:X[_D]and not J[_D]and bool(J[_l]),'tampered_violations':J[_l]});T=os.path.join(A,'selftest_report.json');save_json(T,B);U=sum(1 for A in B[C]if A[_D]);print('selftest ->',T,'| PASS %d/%d'%(U,len(B[C])));return 0 if U==len(B[C])else 1
# ---------------- v3: lint / gain（纯标准库机检） ----------------
import re as _re
ARC_STAGES=[('背景',('背景','background','引言','introduc')),('问题',('问题','缺口','gap','挑战','challenge','动机','motivation')),('方法',('方法','method','approach','设计','制备','合成','模型','framework','pipeline')),('结果',('结果','result','实验','表明','显示','达到','优于','性能','finding','evaluation')),('讨论',('讨论','限制','limitation','discussion','不足','展望','future','威胁')),('结论',('结论','conclusion','总结','summary','takeaway'))]
REF_WHITELIST=('title','abstract','title/abstract','摘要','封面','结论页')
NUM_RE=_re.compile(r'\d+(?:\.\d+)?\s*(?:%|°C|℃|MPa|kPa|Pa|nm|µm|μm|mm|cm|min|mL|μL|mA|ms|m|kg|g|L|h|s|eV|keV|kDa|Hz|rpm|V|W|K|A|倍|例|个|篇|组|位|台)?')
def _squash(s):return ''.join(str(s).split()).lower()
def _arc_stage(title):
	t=str(title).lower()
	for i,(_,kws)in enumerate(ARC_STAGES):
		if any(k in t for k in kws):return i
	return _A
def _bigrams(s):
	s=''.join(ch for ch in str(s)if not ch.isspace());return{s[i:i+2]for i in range(len(s)-1)}or({s}if s else set())
def _quote_fragments(source):
	B=[]
	for A in _re.split('[：:｜|；;]',str(source)):
		A=A.strip()
		if A.startswith('原文'):A=A[2:].strip()
		if len(''.join(A.split()))>=6:B.append(A)
	return B
def cmd_lint(plan_path,text_path=_A,out_path=_A):
	'页级计划机检：叙事弧顺序/备注与页面分离/证据完整；给原文再验逐字引文、ref存在、数值保真。exit 1=有违规。';H=text_path;G=plan_path;E=load_json(G);I=E.get(_K,[]);B=[]
	def A(check,ok,detail=''):B.append({_k:check,_D:bool(ok),_W:detail})
	J=E.get('storyline',{});K=[A for A in('problem','method','key_results','limits')if not str(J.get(A,'')).strip()];A('storyline_complete',not K,'缺 storyline 字段: %s'%','.join(K)if K else'主线四要素(问题/方法/关键结果/限制)齐全')
	L=[(A,B)for(A,B)in enumerate(I,1)if B.get(_a)!=_B];M=[(A,_arc_stage(B.get(_B,'')))for(A,B)in L];N=[(A,B)for(A,B)in M if B is not _A];O=all(N[A][1]<=N[A+1][1]for A in range(len(N)-1));P=any(A==2 for(_,A)in N);Q=any(A==3 for(_,A)in N);A('arc_order',O and P and Q,'阶段序列(背景0→结论5,未识别跳过): %s；须含方法(2)与结果(3)且不倒退'%[A for(_,A)in M])
	C=[]
	for(R,D)in enumerate(I,1):
		S=str(D.get(_M,'')).strip();T=str(D.get(_B,''))+' '+' '.join(A if isinstance(A,str)else str(A.get(_I,''))for A in D.get(_O,[]))
		if not S:C.append((R,'无备注'));continue
		U,V=_bigrams(S),_bigrams(T);W=len(U&V)/len(U)if U else 1.
		if W>.6:C.append((R,'备注复述页面 overlap=%.2f'%W))
	A('notes_separation',not C,'备注与页面文字分离违规: %s'%C if C else'每页备注非空且不复述页面文字')
	C=[]
	for(R,D)in enumerate(I,1):
		X=D.get(_J,[])
		if not X:C.append((R,'无evidence'));continue
		for(Y,F)in enumerate(X):
			if not str(F.get(_Q,'')).strip():C.append((R,'evidence[%d]缺ref'%Y))
			if not str(F.get(_S,'')).strip():C.append((R,'evidence[%d]缺source(章节+原文短句)'%Y))
	A('evidence_complete',not C,'证据缺ref/source: %s'%C if C else'每页≥1条证据且ref/source齐全')
	if H:
		Z=open(H,encoding='utf-8').read();a=_squash(Z);C=[]
		for(R,D)in enumerate(I,1):
			for F in D.get(_J,[]):
				b=_quote_fragments(F.get(_S,''))
				if b and not any(_squash(A)in a for A in b):C.append((R,F.get(_Q,''),str(F.get(_S,''))[:40]))
		A('quote_verbatim',not C,'引文未逐字命中原文: %s'%C if C else'每条证据source含逐字命中原文的短句')
		C=[]
		for(R,D)in enumerate(I,1):
			for F in D.get(_J,[]):
				c=str(F.get(_Q,'')).strip()
				if not c or c.lower()in REF_WHITELIST:continue
				if _squash(c)not in a:C.append((R,c))
		A('ref_grounded',not C,'图表/章节编号在原文不存在(禁止虚构): %s'%C if C else'每个ref(Fig./Table/Sec.)在原文真实存在')
		C=[]
		for(R,D)in enumerate(I,1):
			T=str(D.get(_B,''))+' '+' '.join(A if isinstance(A,str)else str(A.get(_I,''))for A in D.get(_O,[]))
			for d in NUM_RE.findall(T):
				e=_re.sub('\\D','',d)
				if not e:continue
				if _squash(d)in a or e in a:continue
				C.append((R,d.strip()))
		A('numeric_faithful',not C,'页面数值/单位未在原文出现(真算不编造): %s'%C if C else'页面数值逐字可回溯到原文')
	f={'plan':G,'text':H,'items':B,'all_pass':all(A[_D]for A in B)}
	if out_path:save_json(out_path,f)
	print(json.dumps(f,ensure_ascii=_E,indent=1));return 0 if f['all_pass']else 1
def cmd_gain(result_path,baseline_path=_A,out_path=_A):
	'同输入同权限增益对照：提取质量指标，与基线(无Skill同输入运行/平台白板)比差并回写 result.json[gain]。';B=baseline_path;A=result_path
	if not os.path.exists(A):print(json.dumps({'error':'result.json not found: %s'%A},ensure_ascii=_E));return 1
	C=load_json(A)
	def D(r):
		B=r.get(_c,{});C=B.get(_m,{});D=B.get(_y,{}).get(_A0,[]);E=r.get('checklist')or[];F=sum(1 for A in D if str(A.get('source_ref','')).strip()and str(A.get(_S,'')).strip())
		return{_C:r.get(_C),_K:C.get(_K,0),'notes_slides':C.get(_AA,0),'evidence_entries':len(D),'evidence_grounded_ratio':round(F/len(D),3)if D else 0.,'checklist_all_pass':all(A.get(_D)for A in E)if E else _A,'checklist_failed':[A.get(_k)for A in E if not A.get(_D)],_T:len(r.get(_T,[])),_Y:len(r.get(_Y,[]))}
	E=D(C);F={'metrics':E,'comparison_command':'python3 scripts/paper2slides.py gain /app/output/result.json --baseline <baseline_result.json>','fair_comparison':'同一case输入、同一模板、同一软件版本与页数上限；基线为平台白板或无Skill Agent的同输入运行结果；本命令只做指标提取与差值计算，不生成内容'}
	if B is not _A:
		if not os.path.exists(B):print(json.dumps({'error':'baseline not found: %s'%B},ensure_ascii=_E));return 1
		G=D(load_json(B));H={}
		for(I,J)in E.items():
			K=G.get(I)
			if isinstance(J,(int,float))and isinstance(K,(int,float)):H[I]=round(J-K,3)
		L=[A for A in('evidence_grounded_ratio','evidence_entries','notes_slides')if H.get(A,0)>0]
		if E['checklist_all_pass']is _F and G.get('checklist_all_pass')is _E:L.append('checklist_all_pass')
		F['baseline']=G;F['delta']=H;F['improved']=L
	C['gain']=F;save_json(A,C)
	if out_path:save_json(out_path,F)
	print(json.dumps({'gain':F},ensure_ascii=_E,indent=1)[:2000]);return 0
def main(argv):
	E='--result';D='--case';C='--template';A=argv
	if len(A)<3:print(__doc__);return 1
	B=A[1]
	if B=='scaffold':cmd_scaffold(A[2])
	elif B=='build':F=A[A.index(C)+1]if C in A else _A;G=A[A.index(D)+1]if D in A else _A;return cmd_build(A[2],A[3],F,G)
	elif B==_p:H=A[A.index(E)+1]if E in A else _A;return cmd_render(A[2],A[3],H)
	elif B=='selftest':return cmd_selftest(A[2])
	elif B=='lint':H=A[A.index('--text')+1]if'--text'in A else _A;I=A[A.index('--out')+1]if'--out'in A else _A;return cmd_lint(A[2],H,I)
	elif B=='gain':J=A[A.index('--baseline')+1]if'--baseline'in A else _A;K=A[A.index('--out')+1]if'--out'in A else _A;return cmd_gain(A[2],J,K)
	else:print('unknown command:',B);return 1
	return 0
if __name__=='__main__':sys.exit(main(sys.argv))