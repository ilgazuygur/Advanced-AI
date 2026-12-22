/* Hizli simulator: final modelin (policy_final.json) egitildigi ortam.
 * Gercek robotun motor ayarlarini (hardware.py) ve sensor filtresini birebir taklit eder.
 * Her bolumde robot hizi, motor farki, olu bolge, sensor yeri/acisi, gurultu, kopma,
 * Wi-Fi gecikmesi ve engeller rastgele degisir (domain randomization).
 * Derleme: gcc -O3 -march=native -shared -fPIC env.c -o env.so -lm
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#define NO 5
typedef struct{unsigned long long s;
 float x,y,th,vl,vr,V0,dead,ml,mr,rad,fwd,ang,bias,drop; int lag; float pv[8],pw[8];
 float ox[NO],oy[NO],ow[NO],oh[NO],ovx[NO],ovy[NO]; int ot[NO],no;
 float h[3][3]; float f[3][3]; int fn[3],low[3],err[3]; float son[3];
 int sy,ly; float t,kal,dur; int step; } E;
static float U(E*e){e->s^=e->s<<13;e->s^=e->s>>7;e->s^=e->s<<17;return (e->s>>40)/16777216.f;}
static float R(E*e,float a,float b){return a+(b-a)*U(e);}
static float N(E*e){return sqrtf(-2*logf(U(e)+1e-9f))*cosf(6.2831853f*U(e));}
/* robotun merkezinden en yakin duvar/engele uzaklik */
static float clr(E*e,float x,float y){float d=fminf(1-fabsf(x),1-fabsf(y));
 for(int i=0;i<e->no;i++){float q; if(e->ot[i])q=hypotf(x-e->ox[i],y-e->oy[i])-e->ow[i];
  else q=hypotf(fmaxf(fabsf(x-e->ox[i])-e->ow[i],0),fmaxf(fabsf(y-e->oy[i])-e->oh[i],0)); if(q<d)d=q;} return d;}
/* tek isin: (x,y)'den a yonunde ilk carpilan seye uzaklik */
static float cast(E*e,float x,float y,float a){float dx=cosf(a),dy=sinf(a),b=4,t;
 if(dx>1e-6f)b=fminf(b,(1-x)/dx); if(dx<-1e-6f)b=fminf(b,(-1-x)/dx); if(dy>1e-6f)b=fminf(b,(1-y)/dy); if(dy<-1e-6f)b=fminf(b,(-1-y)/dy);
 for(int i=0;i<e->no;i++){ if(e->ot[i]){float fx=x-e->ox[i],fy=y-e->oy[i],B=fx*dx+fy*dy,C=fx*fx+fy*fy-e->ow[i]*e->ow[i],D=B*B-C; if(D>=0){t=-B-sqrtf(D); if(t>=0&&t<b)b=t;}}
  else{float ix=1/(fabsf(dx)<1e-6f?1e-6f:dx),iy=1/(fabsf(dy)<1e-6f?1e-6f:dy);
   float a1=(e->ox[i]-e->ow[i]-x)*ix,a2=(e->ox[i]+e->ow[i]-x)*ix,b1=(e->oy[i]-e->oh[i]-y)*iy,b2=(e->oy[i]+e->oh[i]-y)*iy;
   float lo=fmaxf(fminf(a1,a2),fminf(b1,b2)),hi=fminf(fmaxf(a1,a2),fmaxf(b1,b2)); if(hi>=lo&&lo>=0&&lo<b)b=lo;}}
 return b>0?b:0;}
static float med(float*f,int n){ if(n==1)return f[0]; if(n==2)return (f[0]+f[1])/2; float a=f[0],b=f[1],c=f[2]; return fmaxf(fminf(a,b),fminf(fmaxf(a,b),c));}
/* 3 ToF: 5 isinli koni, gurultu, kopma, sonra hardware.py'deki Filtre ile ayni temizlik */
static void sense(E*e){float r[3];
 for(int i=0;i<3;i++){float an=(1-i)*e->ang,f=i==1?e->fwd:e->fwd-.007f,s=(1-i)*.03f,c=cosf(e->th),sn=sinf(e->th);
  float X=e->x+f*c-s*sn,Y=e->y+f*sn+s*c,d=4; for(int k=0;k<5;k++)d=fminf(d,cast(e,X,Y,e->th+an+(k-2)*.1178f));
  d+=.01f*N(e)+e->bias; float mm=d>1.2f?4000:d*1000; if(mm<20)mm=20; if(U(e)<e->drop)mm=4000; if(U(e)<e->drop*.5f)mm=R(e,0,49);
  if(mm<50){ if(++e->low[i]>=3){e->f[i][0]=e->son[i]<=120?50:4000;e->fn[i]=1;} }
  else{e->low[i]=0; if(e->fn[i]==3){e->f[i][0]=e->f[i][1];e->f[i][1]=e->f[i][2];e->fn[i]=2;} e->f[i][e->fn[i]++]=mm;}
  if(!e->fn[i]){e->f[i][0]=4000;e->fn[i]=1;}
  e->son[i]=med(e->f[i],e->fn[i]); r[i]=e->son[i]/1000;}
 memmove(e->h[1],e->h[0],24); memcpy(e->h[0],r,12);}
/* yeni bolum: robotu ve dunyayi rastgele kur */
static void reset(E*e){unsigned long long s=e->s;memset(e,0,sizeof*e);e->s=s;
 e->V0=R(e,.10,.50);e->dead=R(e,.05,.22);e->ml=R(e,.87,1.13);e->mr=R(e,.87,1.13);e->rad=R(e,.09,.14);e->fwd=R(e,.04,.11);e->ang=R(e,.35,.80);
 e->bias=R(e,-.02,.02);e->drop=R(e,0,.04);e->lag=1+(int)(U(e)*4);e->dur=-1;
 e->no=(int)(U(e)*(NO+1)); for(int i=0;i<e->no;i++){e->ot[i]=U(e)<.6f;e->ox[i]=R(e,-.75,.75);e->oy[i]=R(e,-.75,.75);e->ow[i]=R(e,.04,.11);e->oh[i]=R(e,.04,.11);
  if(U(e)<.25f){e->ovx[i]=R(e,-.12,.12);e->ovy[i]=R(e,-.12,.12);}}
 int ok=0;for(int k=0;k<300;k++){e->x=R(e,-.85,.85);e->y=R(e,-.85,.85);if(clr(e,e->x,e->y)>e->rad+.08f){ok=1;break;}} if(!ok){e->no=0;e->x=e->y=0;}
 e->th=R(e,-3.14159f,3.14159f); for(int i=0;i<3;i++)e->son[i]=4000;
 sense(e);memcpy(e->h[1],e->h[0],12);memcpy(e->h[2],e->h[0],12);}
/* 5 eylem: ileri, sola kavis, saga kavis, yerinde sola, yerinde saga */
static const float AV[5]={.2f,.12f,.12f,0,0},AW[5]={0,1.5f,-1.5f,2.5f,-2.5f};
static float ratio(float h){if(fabsf(h)<.05f)return 0;float o=fmaxf(1,fabsf(h)/.2f);return h>0?o:-o;}
static void obs(E*e,float*o){for(int j=0;j<3;j++)for(int i=0;i<3;i++)o[j*3+i]=fminf(1,e->h[j][i]/1.5f);}
int esize(){return sizeof(E);}
void init(E*e,int n,int seed,float*o){for(int i=0;i<n;i++){e[i].s=88172645463325252ULL^((unsigned long long)(seed*1000+i+1)*0x9E3779B97F4A7C15ULL);for(int k=0;k<9;k++)U(e+i);reset(e+i);obs(e+i,o+9*i);}}
void stepn(E*es,int n,const int*act,float*o,float*rew,int*done,int*trunc,float*tob){
 for(int q=0;q<n;q++){E*e=es+q; e->t+=.05f; float v=AV[act[q]],w=AW[act[q]];
  e->pv[e->lag]=v;e->pw[e->lag]=w;v=e->pv[0];w=e->pw[0];memmove(e->pv,e->pv+1,28);memmove(e->pw,e->pw+1,28);
  if(e->h[0][1]<.07f&&v>0)v=0;   /* car_client.py guvenlik freni */
  /* hardware.py Motors.drive ile ayni: sol kalkis gucu 0.50 -> 0.35, sag 0.30 */
  float L=ratio(v-w*.065f),Rr=ratio(v+w*.065f);int y=(L>0)-(L<0);float g=0;
  if(!y){if(e->sy){e->dur=e->t;e->ly=e->sy;}e->sy=0;}
  else{ if(!e->sy){if(y!=e->ly||e->t-e->dur>=.15f)e->kal=e->t;}else if(y!=e->sy)e->kal=e->t; e->sy=y; g=.5f-.15f*fminf(1,(e->t-e->kal)/.3f);}
  float dl=fmaxf(-.75f,fminf(.75f,L*g)),dr=fmaxf(-.75f,fminf(.75f,Rr*.3f));
  float tl=copysignf(e->V0*e->ml*fmaxf(0,fabsf(dl)-e->dead)/(.35f-e->dead),dl),tr=copysignf(e->V0*e->mr*fmaxf(0,fabsf(dr)-e->dead)/(.30f-e->dead),dr);
  float dist=0;int cr=0;
  for(int k=0;k<5;k++){e->vl+=(tl-e->vl)*.1f;e->vr+=(tr-e->vr)*.1f;float V=(e->vl+e->vr)/2;e->th+=(e->vr-e->vl)/.13f*.01f;e->x+=V*cosf(e->th)*.01f;e->y+=V*sinf(e->th)*.01f;dist+=V*.01f;}
  for(int i=0;i<e->no;i++){e->ox[i]+=e->ovx[i]*.05f;e->oy[i]+=e->ovy[i]*.05f;if(fabsf(e->ox[i])>.85f)e->ovx[i]=-copysignf(e->ovx[i],e->ox[i]);if(fabsf(e->oy[i])>.85f)e->ovy[i]=-copysignf(e->ovy[i],e->oy[i]);}
  cr=clr(e,e->x,e->y)<=e->rad; e->step++; sense(e);
  /* odul: ileri gidilen yol (donmeler icin 0), carpma -10 */
  rew[q]=.2f*dist/(.05f*e->V0)*(act[q]<3?1:.0f)-(cr?10:0); trunc[q]=!cr&&e->step>=1000; done[q]=cr||trunc[q]; obs(e,tob+9*q);
  if(done[q])reset(e); obs(e,o+9*q);}}
