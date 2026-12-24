/* SPDX-License-Identifier: MIT
 * Prepare/read one owned virtual ALSA element; no audio-focus policy here.
 */
#include <alsa/asoundlib.h>
#include <stdio.h>
#include <string.h>

int main(int argc,char **argv)
{
    int prepare=argc==2 && !strcmp(argv[1],"prepare"),result=1,error;
    snd_ctl_t *control=NULL;
    snd_pcm_t *pcm=NULL;
    snd_ctl_elem_info_t *info;
    snd_ctl_elem_value_t *value;
    if(argc!=2 || (!prepare && strcmp(argv[1],"status")))return 2;
    if(prepare) {
        error=snd_pcm_open(&pcm,"cmu_lab_media",SND_PCM_STREAM_PLAYBACK,0);
        if(error<0){fprintf(stderr,"MIXER_PREPARE_FAILED %s\n",snd_strerror(error));return 1;}
        snd_pcm_close(pcm);
    }
    error=snd_ctl_open(&control,"hw:0",0);
    if(error<0){fprintf(stderr,"MIXER_CONTROL_FAILED %s\n",snd_strerror(error));return 1;}
    snd_ctl_elem_info_alloca(&info);
    snd_ctl_elem_value_alloca(&value);
    snd_ctl_elem_info_set_interface(info,SND_CTL_ELEM_IFACE_MIXER);
    snd_ctl_elem_info_set_name(info,"driversideMute");
    if(snd_ctl_elem_info(control,info)<0 ||
       snd_ctl_elem_info_get_type(info)!=SND_CTL_ELEM_TYPE_INTEGER ||
       snd_ctl_elem_info_get_count(info)!=2 || snd_ctl_elem_info_get_min(info)!=0 ||
       snd_ctl_elem_info_get_max(info)!=99) {
        fputs("MIXER_CONTROL_IDENTITY_MISMATCH\n",stderr);goto done;
    }
    snd_ctl_elem_value_set_interface(value,SND_CTL_ELEM_IFACE_MIXER);
    snd_ctl_elem_value_set_name(value,"driversideMute");
    if(snd_ctl_elem_read(control,value)<0)goto done;
    long left=snd_ctl_elem_value_get_integer(value,0),right=snd_ctl_elem_value_get_integer(value,1);
    if(prepare && (left!=99 || right!=99)) {
        fputs("MIXER_INITIAL_GAIN_MISMATCH\n",stderr);goto done;
    }
    printf("ORIGINAL_MIXER_ENDPOINT left=%ld right=%ld min=0 max=99 virtual=true\n",left,right);
    result=0;
done:
    snd_ctl_close(control);
    return result;
}
