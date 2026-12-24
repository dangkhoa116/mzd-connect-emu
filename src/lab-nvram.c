// SPDX-License-Identifier: GPL-2.0-only
/* One explicit lighting NVRAM key for the generic-kernel device lab.
 * The original libjcinvram reads/writes this sysfs interface unchanged.
 * Persistence is handled by the bounded guest supervisor, not flash timing.
 */
#include <linux/device.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/string.h>

static struct class *bank;
static struct device *config;
static DEFINE_MUTEX(mode_lock);
static char mode[8]="auto";
static ssize_t bright_show(struct device *dev,struct device_attribute *attr,char *buf)
{
    ssize_t n;mutex_lock(&mode_lock);n=scnprintf(buf,PAGE_SIZE,"%s",mode);mutex_unlock(&mode_lock);return n;
}
static ssize_t bright_store(struct device *dev,struct device_attribute *attr,const char *buf,size_t count)
{
    const char *next=sysfs_streq(buf,"auto") ? "auto" : sysfs_streq(buf,"day") ? "day" : sysfs_streq(buf,"night") ? "night" : NULL;
    if(!next)return -EINVAL;
    mutex_lock(&mode_lock);strscpy(mode,next,sizeof(mode));mutex_unlock(&mode_lock);return count;
}
static struct device_attribute bright=__ATTR(lvds_bright_mode,0600,bright_show,bright_store);
static struct attribute *keys[]={&bright.attr,NULL};
static const struct attribute_group key_group={.name="keys",.attrs=keys};
static ssize_t commit_store(struct device *dev,struct device_attribute *attr,const char *buf,size_t count){return count;}
static DEVICE_ATTR_WO(commit);
static int __init lighting_init(void)
{
    int rc;
    bank=class_create(THIS_MODULE,"nvram");if(IS_ERR(bank))return PTR_ERR(bank);
    config=device_create(bank,NULL,0,NULL,"nv-config");
    if(IS_ERR(config)){rc=PTR_ERR(config);class_destroy(bank);return rc;}
    rc=sysfs_create_group(&config->kobj,&key_group);
    if(!rc)rc=device_create_file(config,&dev_attr_commit);
    if(rc){device_unregister(config);class_destroy(bank);return rc;}
    pr_info("CMU_LAB_NVRAM lighting key only; no complete flash model\n");return 0;
}
static void __exit lighting_exit(void)
{
    device_remove_file(config,&dev_attr_commit);sysfs_remove_group(&config->kobj,&key_group);
    device_unregister(config);class_destroy(bank);
}
module_init(lighting_init);module_exit(lighting_exit);
MODULE_LICENSE("GPL");
