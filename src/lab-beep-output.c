/* SPDX-License-Identifier: MIT
 * Explicit lab transducer at the MCU boundary, not a replacement beep policy.
 * Only the observed short-beep wire tuple is supported. 3 kHz / 20 ms / gain
 * are lab choices until a physical MCU/speaker trace establishes calibration.
 */
#include <alsa/asoundlib.h>
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

int main(void)
{
    const char *path="/tmp/lab-beep-output.sock";
    int fd=socket(AF_UNIX,SOCK_DGRAM,0);
    struct sockaddr_un address={.sun_family=AF_UNIX};
    snprintf(address.sun_path,sizeof(address.sun_path),"%s",path);
    unlink(path);
    if(fd<0 || bind(fd,(struct sockaddr *)&address,sizeof(address)) || chmod(path,0600))return 1;
    setvbuf(stdout,NULL,_IOLBF,0);
    puts("LAB_BEEP_OUTPUT_READY mapping=modeled_short frequency=3000 duration_ms=20 amplitude=4000 physical_calibration=false");
    const uint8_t short_beep[5]={3,0,1,2,0};
    /* dmix drain can finish before the hardware buffer has played the final
     * client samples. Keep two full hardware buffers of silence behind the
     * short pulse so closing an otherwise-idle endpoint cannot cut it off. */
    enum { TONE_FRAMES=882, GUARD_FRAMES=8192, TOTAL_FRAMES=TONE_FRAMES+GUARD_FRAMES };
    int16_t samples[TOTAL_FRAMES*2]={0};
    for(unsigned i=0;i<882;i++)samples[2*i]=samples[2*i+1]=(int16_t)(4000*sin(2*3.141592653589793*3000*i/44100));
    unsigned sequence=0;
    for(;;) {
        uint8_t wire[5];ssize_t size=recv(fd,wire,sizeof(wire),MSG_TRUNC);
        if(size!=5 || memcmp(wire,short_beep,5)) {puts("LAB_BEEP_UNSUPPORTED_WIRE");continue;}
        snd_pcm_t *pcm=NULL;
        int error=snd_pcm_open(&pcm,"cmu_lab_mix",SND_PCM_STREAM_PLAYBACK,0);
        if(error>=0)error=snd_pcm_set_params(pcm,SND_PCM_FORMAT_S16_LE,SND_PCM_ACCESS_RW_INTERLEAVED,2,44100,1,100000);
        unsigned offset=0;
        while(error>=0 && offset<TOTAL_FRAMES) {
            snd_pcm_sframes_t count=snd_pcm_writei(pcm,samples+2*offset,TOTAL_FRAMES-offset);
            if(count<0) {error=snd_pcm_recover(pcm,(int)count,1);if(error>=0)continue;}
            else if(count==0)error=-EIO;
            else offset+=(unsigned)count;
        }
        if(error>=0)error=snd_pcm_drain(pcm);
        if(pcm)snd_pcm_close(pcm);
        struct timespec now;clock_gettime(CLOCK_MONOTONIC,&now);
        printf("LAB_BEEP_RENDERED sequence=%u ms=%lld frames=%u result=%d modeled=true\n",++sequence,
               (long long)now.tv_sec*1000+now.tv_nsec/1000000,offset,error);
    }
}
