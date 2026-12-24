/* SPDX-License-Identifier: MIT
 * One hash-bound original consumer global, read only. No caller-supplied PID
 * or address. Firmware identity is checked by the --lab-vehicle builder.
 */
#include <dirent.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(void)
{
    DIR *dir=opendir("/proc");if(!dir)return 1;
    struct dirent *entry;unsigned matches=0;uint16_t value=0;
    while((entry=readdir(dir))) {
        if(!*entry->d_name || strspn(entry->d_name,"0123456789")!=strlen(entry->d_name))continue;
        char path[320];snprintf(path,sizeof(path),"/proc/%s/maps",entry->d_name);
        FILE *maps=fopen(path,"r");if(!maps)continue;
        char line[1024];unsigned long base=0;
        while(fgets(line,sizeof(line),maps)) {
            unsigned long start,end,offset;char perms[5];
            if(strstr(line,"/jci/settings/svcjciblmsettings.so") &&
               sscanf(line,"%lx-%lx %4s %lx",&start,&end,perms,&offset)==4 && offset==0) {
                base=start;break;
            }
        }
        fclose(maps);if(!base)continue;
        snprintf(path,sizeof(path),"/proc/%s/mem",entry->d_name);
        int fd=open(path,O_RDONLY);if(fd<0){closedir(dir);return 1;}
        uint8_t bytes[2];ssize_t n=pread(fd,bytes,2,(off_t)(base+0x10ee58));
        uint32_t descriptors[2];
        ssize_t dn=pread(fd,descriptors,sizeof(descriptors),(off_t)(base+0x10f48c));close(fd);
        if(n!=2){closedir(dir);return 1;}
        value=bytes[0]|bytes[1]<<8;matches++;
        if(dn==(ssize_t)sizeof(descriptors)) {
            snprintf(path,sizeof(path),"/proc/%s/fdinfo/%u",entry->d_name,descriptors[1]);
            FILE *info=fopen(path,"r");
            if(info) {
                char record[256];
                while(fgets(record,sizeof(record),info)) {
                    if(!strncmp(record,"tfd:",4))printf("ORIGINAL_GPIO_EPOLL_FDINFO %s",record);
                }
                fclose(info);
            }
        }
    }
    closedir(dir);
    if(matches!=1 || value>3){fprintf(stderr,"Lighting consumer unavailable or ambiguous\n");return 1;}
    printf("ORIGINAL_BLM_DAY_NIGHT %u\n",value);return 0;
}
