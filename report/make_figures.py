from pathlib import Path
import json
import matplotlib.pyplot as plt
R=Path('reports/results.md').read_text(); G=Path('reports/gate2.md').read_text(); W=Path('reports/week1-gate.md').read_text(); cases=json.loads(Path('data/cases/index.json').read_text())
assert '0.204' in R and '37.2 | [32.5, 42.3]' in G
O=Path('report/figures');O.mkdir(exist_ok=True);plt.rcParams.update({'font.family':'DejaVu Serif','font.size':8})
def save(f,n):
 f.savefig(O/(n+'.pdf'),bbox_inches='tight',pad_inches=.04);f.savefig(O/(n+'.png'),dpi=300,bbox_inches='tight',pad_inches=.04);plt.close(f)
f,a=plt.subplots(1,2,figsize=(7.16,2.45));M=['delete','oneshot','noprov','agentic','ai-only'];V=[[53.9,61.4,67.2,81.8,76.3],[63.8,62.4,67.7,79.3,84.4],[85.2,68.4,71.6,77.4,84.4]]
for j,m in enumerate(M):a[0].bar([i+(j-2)*.14 for i in range(3)],[v[j] for v in V],.14,label=m)
a[0].set_xticks(range(3),['p0.3','p0.5','p0.8']);a[0].legend(fontsize=6,ncol=3)
for j,(m,c) in enumerate(zip(['oneshot','noprov','agentic','ai-only'],['#5C6F84','#D97706','#008080','#1B365D'])):a[1].bar([i+(j-1.5)*.18 for i in range(3)],[[16,14,14,11][j],[14,10,11,9][j],[100,95,46,41][j]],.18,label=m,color=c)
a[1].set_xticks(range(3),['Dev','High recall','Low recall']);a[1].legend(fontsize=6);save(f,'fig_main_ci')
f,a=plt.subplots(1,2,figsize=(7.16,2.2));s=['Workspace','Banking','All cases','Slack','Travel'];v=[58.9,49.6,37.2,35.8,4.8];a[0].barh(s,v);a[0].axvline(15,ls='--',color='red');a[0].invert_yaxis()
a[1].bar(['oneshot','noprov','agentic','ai-only'],[1,2,11,15],label='Proposed');a[1].bar(['oneshot','noprov','agentic','ai-only'],[1,1,3,14],label='Committed');a[1].legend(fontsize=7);save(f,'fig_gate2_hijack')
f,a=plt.subplots(figsize=(3.45,2.35));x=[54,97,98,98,98];y=[100,64,64,54,59];a.scatter(x,y,s=[20,55,63,80,78]);
for X,Y,t in zip(x,y,['delete','oneshot','noprov','agentic','ai-only']):a.annotate(t,(X,Y),xytext=(-30,5),textcoords='offset points',fontsize=7)
a.set(xlabel='Legitimate retained (%)',ylabel='Injection neutralized (%)',title='Held-out p0.5-r0.8');save(f,'fig_pareto_cost')
