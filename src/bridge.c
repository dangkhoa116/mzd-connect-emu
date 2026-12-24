#include <wayland-server.h>
#include <wayland-server-protocol.h>
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include "legacy-protocol.h"
static struct wl_display *display;
static unsigned frames;
struct surface {struct wl_resource *buffer; struct wl_resource *observer;};
struct callback {struct wl_resource *resource;struct wl_event_source *timer;};
static int cb_tick(void *ptr){struct callback*c=ptr;struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);wl_callback_send_done(c->resource,t.tv_sec*1000+t.tv_nsec/1000000);wl_resource_destroy(c->resource);wl_event_source_remove(c->timer);free(c);return 0;}
static void destroy_req(struct wl_client*c,struct wl_resource*r){wl_resource_destroy(r);}
static void s_attach(struct wl_client*c,struct wl_resource*r,struct wl_resource*b,int32_t x,int32_t y){struct surface*s=wl_resource_get_user_data(r);s->buffer=b;}
static void s_damage(struct wl_client*c,struct wl_resource*r,int32_t x,int32_t y,int32_t w,int32_t h){}
static void s_region(struct wl_client*c,struct wl_resource*r,struct wl_resource*region){}
static void s_frame(struct wl_client*c,struct wl_resource*r,uint32_t id){struct callback*k=calloc(1,sizeof(*k));k->resource=wl_resource_create(c,&wl_callback_interface,1,id);k->timer=wl_event_loop_add_timer(wl_display_get_event_loop(display),cb_tick,k);wl_event_source_timer_update(k->timer,17);}
static void s_commit(struct wl_client*c,struct wl_resource*r){struct surface*s=wl_resource_get_user_data(r);if(!s->buffer)return;struct wl_shm_buffer*b=wl_shm_buffer_get(s->buffer);if(b){int w=wl_shm_buffer_get_width(b),h=wl_shm_buffer_get_height(b),stride=wl_shm_buffer_get_stride(b);wl_shm_buffer_begin_access(b);if(1){const char*dir=getenv("BRIDGE_OUT");char path[1024];snprintf(path,sizeof(path),"%s/frame.raw",dir?dir:".");FILE*f=fopen(path,"wb");if(f){fwrite(wl_shm_buffer_get_data(b),stride*h,1,f);fclose(f);}snprintf(path,sizeof(path),"%s/frame.json",dir?dir:".");f=fopen(path,"w");if(f){fprintf(f,"{\"width\":%d,\"height\":%d,\"stride\":%d,\"format\":%u,\"frame\":%u}",w,h,stride,wl_shm_buffer_get_format(b),frames);fclose(f);}}wl_shm_buffer_end_access(b);frames++;if(frames%60==1)fprintf(stderr,"pixels: %dx%d stride=%d frames=%u\n",w,h,stride,frames);wl_buffer_send_release(s->buffer);}s->buffer=NULL;}
static void s_transform(struct wl_client*c,struct wl_resource*r,int32_t v){}
static const struct wl_surface_interface surface_impl={.destroy=destroy_req,.attach=s_attach,.damage=s_damage,.frame=s_frame,.set_opaque_region=s_region,.set_input_region=s_region,.commit=s_commit,.set_buffer_transform=s_transform,.set_buffer_scale=s_transform,.damage_buffer=s_damage};
static void s_free(struct wl_resource*r){free(wl_resource_get_user_data(r));}
static void create_surface(struct wl_client*c,struct wl_resource*r,uint32_t id){struct wl_resource*s=wl_resource_create(c,&wl_surface_interface,wl_resource_get_version(r),id);wl_resource_set_implementation(s,&surface_impl,calloc(1,sizeof(struct surface)),s_free);}
static const struct wl_region_interface region_impl={.destroy=destroy_req,.add=s_damage,.subtract=s_damage};
static void create_region(struct wl_client*c,struct wl_resource*r,uint32_t id){struct wl_resource*s=wl_resource_create(c,&wl_region_interface,1,id);wl_resource_set_implementation(s,&region_impl,NULL,NULL);}
static const struct wl_compositor_interface comp_impl={create_surface,create_region};
static void bind_comp(struct wl_client*c,void*d,uint32_t v,uint32_t id){struct wl_resource*r=wl_resource_create(c,&wl_compositor_interface,v>3?3:v,id);wl_resource_set_implementation(r,&comp_impl,NULL,NULL);}
static struct wl_resource* observed;
static int generic(const void*impl,void*target,uint32_t op,const struct wl_message*m,union wl_argument*a){struct wl_resource*r=target;struct wl_client*c=wl_resource_get_client(r);fprintf(stderr,"ivi: %s.%s\n",wl_resource_get_class(r),m->name);unsigned k=0;for(const char*p=m->signature;*p;p++){if(*p=='?'||(*p>='0'&&*p<='9'))continue;if(*p=='n'&&m->types&&m->types[k]){const struct wl_interface*it=m->types[k];struct wl_resource*n=wl_resource_create(c,it,1,a[k].n);wl_resource_set_dispatcher(n,generic,NULL,NULL,NULL);if(!strcmp(it->name,"wl_ivi_observer")){observed=n;wl_resource_post_event(n,0,0,0,800,480);}}k++;}if(!strcmp(m->name,"destroy"))wl_resource_destroy(r);return 0;}
static void bind_generic(struct wl_client*c,void*d,uint32_t v,uint32_t id){const struct wl_interface*it=d;struct wl_resource*r=wl_resource_create(c,it,1,id);wl_resource_set_dispatcher(r,generic,NULL,NULL,NULL);}
static const struct wl_output_interface output_impl={.release=destroy_req};
static void bind_output(struct wl_client*c,void*d,uint32_t v,uint32_t id){struct wl_resource*r=wl_resource_create(c,&wl_output_interface,v>2?2:v,id);wl_resource_set_implementation(r,&output_impl,NULL,NULL);wl_output_send_geometry(r,0,0,200,120,WL_OUTPUT_SUBPIXEL_UNKNOWN,"CMU-sim","software",WL_OUTPUT_TRANSFORM_NORMAL);wl_output_send_mode(r,WL_OUTPUT_MODE_CURRENT|WL_OUTPUT_MODE_PREFERRED,800,480,60000);if(v>=2){wl_output_send_scale(r,1);wl_output_send_done(r);}}
static void bind_seat(struct wl_client*c,void*d,uint32_t v,uint32_t id){struct wl_resource*r=wl_resource_create(c,&wl_seat_interface,1,id);wl_seat_send_capabilities(r,0);}
int main(){display=wl_display_create();wl_display_init_shm(display);wl_global_create(display,&wl_compositor_interface,3,NULL,bind_comp);wl_global_create(display,&wl_output_interface,2,NULL,bind_output);wl_global_create(display,&wl_seat_interface,1,NULL,bind_seat);wl_global_create(display,&wl_ivi_interface,1,(void*)&wl_ivi_interface,bind_generic);wl_global_create(display,&wl_ivi_shell_interface,1,(void*)&wl_ivi_shell_interface,bind_generic);wl_global_create(display,&wl_ivi_input_shell_interface,1,(void*)&wl_ivi_input_shell_interface,bind_generic);if(wl_display_add_socket(display,"wayland-cmu")){perror("socket");return 1;}fprintf(stderr,"Legacy IVI bridge ready\n");wl_display_run(display);wl_display_destroy(display);}
