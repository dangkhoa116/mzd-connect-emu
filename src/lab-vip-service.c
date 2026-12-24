/* SPDX-License-Identifier: GPL-2.0-only
 * Opt-in synthetic VIP peer with bounded local controls. The unchanged
 * external vip-protocol engine supplies framing, ACK, retransmit and startup.
 * This is not original MCU execution or a CAN/physical-controller model.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include "gpio/vip-transport.h"
#include "vip-protocol.h"
#include "lab-vip-events.h"
#include "lab-hud-wire.h"

#define CONTROL "/tmp/lab-vip.sock"
#define CLIENT "/tmp/lab-vip-client.sock"
#define CAPACITY 64
struct command { char feature[24]; int32_t value; };
struct pending { uint8_t frame[20]; unsigned sequence; char feature[24]; int value; };
static long millis(void) {
    struct timespec t; if (clock_gettime(CLOCK_MONOTONIC,&t)) abort();
    return t.tv_sec*1000L+t.tv_nsec/1000000;
}
static struct sockaddr_un address(const char *path) {
    struct sockaddr_un a; memset(&a,0,sizeof(a)); a.sun_family=AF_UNIX;
    snprintf(a.sun_path,sizeof(a.sun_path),"%s",path); return a;
}
static int client(int argc,char **argv) {
    if (argc!=4 || strcmp(argv[1],"--send") || strlen(argv[2])>=24) return 64;
    char *end; errno=0; long v=strtol(argv[3],&end,10);
    if (errno || !*argv[3] || *end || v<0 || v>65535) return 64;
    struct command c; memset(&c,0,sizeof(c));
    snprintf(c.feature,sizeof(c.feature),"%s",argv[2]); c.value=(int32_t)v;
    uint8_t bytes[16]; unsigned id,length;
    if (!lab_vip_event(c.feature,c.value,&id,bytes,&length)) return 64;
    int fd=socket(AF_UNIX,SOCK_DGRAM,0); if (fd<0) return 1;
    struct sockaddr_un self=address(CLIENT), peer=address(CONTROL);
    unlink(CLIENT);
    int rc=1;
    if (!bind(fd,(struct sockaddr *)&self,sizeof(self)) &&
        sendto(fd,&c,sizeof(c),0,(struct sockaddr *)&peer,sizeof(peer))==(ssize_t)sizeof(c)) {
        struct pollfd p={.fd=fd,.events=POLLIN};
        if (poll(&p,1,2500)>0) {
            char reply[160]; ssize_t n=read(fd,reply,sizeof(reply)-1);
            if (n>0) { reply[n]=0; puts(reply); rc=strncmp(reply,"QUEUED ",7)!=0; }
        }
    }
    if (rc) perror("Lab VIP control");
    close(fd); unlink(CLIENT); return rc;
}
int main(int argc,char **argv) {
    if (argc>1 && !strcmp(argv[1],"--send")) return client(argc,argv);
    if (argc!=3 || strcmp(argv[1],"--tau-state") || strcmp(argv[2],"connected")) return 64;
    int fd=open("/dev/mazda_vip_transport",O_RDWR|O_NONBLOCK);
    int control=socket(AF_UNIX,SOCK_DGRAM|SOCK_NONBLOCK,0);
    struct sockaddr_un local=address(CONTROL); unlink(CONTROL);
    if (fd<0 || control<0 || bind(control,(struct sockaddr *)&local,sizeof(local))) { perror("Lab VIP start"); return 1; }
    setvbuf(stdout,NULL,_IOLBF,0);
    puts("LAB_VIP_READY synthetic input through original VIM/VBS; not CAN/MCU execution");
    struct vip_link link={.tau_state=1};
    struct pending queue[CAPACITY],active; memset(&active,0,sizeof(active));
    unsigned head=0,count=0,sequence=0; long slot=0,heartbeat=0; int reported=0;
    for (;;) {
        long now=millis();
        struct pollfd polls[2]={{.fd=fd,.events=POLLIN},{.fd=control,.events=POLLIN}};
        if (now>=slot) {
            if (ioctl(fd,VIP_RAISE_IRQ) && errno!=ENOTCONN && errno!=ESRCH) { perror("Lab VIP slot"); return 1; }
            slot=now+100;
        }
        if (count && !link.queued && link.hello_acked && link.vbs_ready && !link.vbs_ready_pending && !link.tau_pending) {
            active=queue[head]; head=(head+1)%CAPACITY; count--;
            memcpy(link.outbound,active.frame,20); link.tx_id=active.frame[0]|active.frame[1]<<8;
            link.queued=true; link.sent=false;
            printf("LAB_VIP_SENT sequence=%u feature=%s value=%d id=0x%03x\n",active.sequence,active.feature,active.value,link.tx_id);
        }
        if (now>=heartbeat) { vip_heartbeat(&link); heartbeat=now+1000; }
        int ready=poll(polls,2,20);
        if (ready<0 && errno==EINTR) continue;
        if (ready<0) return 1;
        if (polls[1].revents&POLLIN) {
            struct command c; struct sockaddr_un sender; socklen_t length=sizeof(sender);
            ssize_t n=recvfrom(control,&c,sizeof(c),MSG_TRUNC,(struct sockaddr *)&sender,&length);
            char reply[160]="REJECTED invalid event"; unsigned id,size; uint8_t payload[16];
            if (n==(ssize_t)sizeof(c) && memchr(c.feature,0,sizeof(c.feature))) {
                if (count==CAPACITY) snprintf(reply,sizeof(reply),"REJECTED queue full");
                else if (lab_vip_event(c.feature,c.value,&id,payload,&size)) {
                    struct pending *p=&queue[(head+count)%CAPACITY]; memset(p,0,sizeof(*p));
                    p->sequence=++sequence; p->value=c.value; memcpy(p->feature,c.feature,sizeof(c.feature));
                    vip_frame(p->frame,id,payload,size); count++;
                    snprintf(reply,sizeof(reply),"QUEUED sequence=%u feature=%s value=%d",p->sequence,p->feature,p->value);
                }
            }
            if (n>=0) (void)sendto(control,reply,strlen(reply),0,(struct sockaddr *)&sender,length);
        }
        if (!(polls[0].revents&POLLIN)) continue;
        struct vip_packet packet; ssize_t n=read(fd,&packet,sizeof(packet));
        if (n<0 && errno==EAGAIN) continue;
        if (n!=VIP_HEADER_SIZE+20 || packet.length!=20 || packet.mode!=3) return 1;
        int incoming=vip_decode(packet.data), was_sent=link.sent;
        uint8_t response[20]; int id=vip_exchange(&link,packet.data,response);
        if (active.sequence && was_sent && incoming==VIP_ACK) {
            printf("LAB_VIP_ACK sequence=%u feature=%s value=%d\n",active.sequence,active.feature,active.value);
            active.sequence=0;
        }
        if (id>=0) printf("VIP_MESSAGE id=0x%03x length=%u\n",id,packet.data[2]);
        if(id>=0)lab_hud_wire(id,packet.data+3,packet.data[2],millis());
        /* Only new, checksum-accepted VBS BeepControl messages reach this
         * endpoint. Transport retransmissions are filtered by vip_exchange. */
        if (id==0x188 && packet.data[2]==7 && packet.data[3]==0xa0 && packet.data[4]==0x27) {
            printf("ORIGINAL_MCU_BEEP ms=%ld fields=%u,%u,%u,%u,%u\n",millis(),
                   packet.data[5],packet.data[6],packet.data[7],packet.data[8],packet.data[9]);
            struct sockaddr_un output=address("/tmp/lab-beep-output.sock");
            if (access("/tmp/lab-beep-output",X_OK)==0 &&
                sendto(control,packet.data+5,5,MSG_DONTWAIT,(struct sockaddr *)&output,sizeof(output))!=5)
                perror("Lab beep endpoint delivery");
        }
        memcpy(packet.data,response,20);
        if (write(fd,&packet,n)!=n) return 1;
        if (link.hello_acked && !reported) { puts("VIP_HELLO_ACKED"); reported=1; }
    }
}
