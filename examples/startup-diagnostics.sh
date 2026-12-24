#!/bin/sh
# Private, read-only evidence. Do not publish raw firmware/service logs.
capture() {
 if [ -r "$2" ]; then
  echo "CMUEMU_DIAGNOSTIC_BEGIN $1"
  busybox head -c 8388608 "$2" | gzip -c | busybox base64
  echo "CMUEMU_DIAGNOSTIC_END $1"
 fi
}
for name in sm-syslog opera sm nativegui display vip vim audio-config winston; do
 capture "$name" "/tmp/$name.log"
done
for pid in $(busybox pidof sm_svclauncher svcjcinativeguictrl); do
 capture "maps-$pid" "/proc/$pid/maps"
done
