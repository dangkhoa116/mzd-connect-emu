#define WL_EGL_PLATFORM
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <wayland-client.h>
#include <wayland-egl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static struct wl_compositor *comp;
static void global(void*d,struct wl_registry*r,uint32_t n,const char*name,uint32_t v){if(!strcmp(name,"wl_compositor"))comp=wl_registry_bind(r,n,&wl_compositor_interface,3);}
static void removed(void*d,struct wl_registry*r,uint32_t n){}
int main(){struct wl_display*d=wl_display_connect(NULL);if(!d){perror("display");return 1;}struct wl_registry*r=wl_display_get_registry(d);struct wl_registry_listener li={global,removed};wl_registry_add_listener(r,&li,NULL);wl_display_roundtrip(d);struct wl_surface*s=wl_compositor_create_surface(comp);struct wl_egl_window*w=wl_egl_window_create(s,800,480);EGLDisplay e=eglGetDisplay(d);EGLint a,b,n;printf("init %d err %x\n",eglInitialize(e,&a,&b),eglGetError());eglBindAPI(EGL_OPENGL_ES_API);EGLint at[]={EGL_SURFACE_TYPE,EGL_WINDOW_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_ES2_BIT,EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_ALPHA_SIZE,8,EGL_NONE};EGLConfig cfg;eglChooseConfig(e,at,&cfg,1,&n);EGLint ctxat[]={EGL_CONTEXT_CLIENT_VERSION,2,EGL_NONE};EGLContext ctx=eglCreateContext(e,cfg,EGL_NO_CONTEXT,ctxat);EGLSurface surf=eglCreateWindowSurface(e,cfg,w,NULL);printf("make %d err%x\n",eglMakeCurrent(e,surf,surf,ctx),eglGetError());printf("renderer %s version %s\n",glGetString(GL_RENDERER),glGetString(GL_VERSION));glViewport(0,0,800,480);for(int i=0;i<3;i++){glClearColor(1,0,0,1);glClear(GL_COLOR_BUFFER_BIT);unsigned char pix[4];glReadPixels(10,10,1,1,GL_RGBA,GL_UNSIGNED_BYTE,pix);glFinish();printf("pixel %u %u %u %u err%x\n",pix[0],pix[1],pix[2],pix[3],glGetError());eglSwapBuffers(e,surf);wl_display_roundtrip(d);usleep(100000);}return 0;}
