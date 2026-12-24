# Sourced by video-run.sh with cmuemu.carplay, when the video controller is up.
# The car's own CarPlay player gets a test film from src/carplay-screen.c over a
# local TCP connection. The controller must allow it, as MMUI asks it to.
export LD_LIBRARY_PATH=/usr/lib:/jci/lib:/lib:/usr/lib/imx-mm/audio-codec:/usr/lib/imx-mm/parser:/usr/lib/imx-mm/video-codec
# cmuemu.android: the same for the car's own Android Auto player.
if grep -q cmuemu.android /proc/cmdline; then
    take=android give=send-android device=5
else
    take=receive give=send device=4
fi
/tmp/lab/carplay-screen $take 7100 > /tmp/carplay.log 2>&1 &
receiver=$!
n=0
while ! grep -q 'CARPLAY READY' /tmp/carplay.log && kill -0 "$receiver" && [ "$n" -lt 60 ]; do sleep 1; n=$((n+1)); done
echo "CMUEMU_PLAYER_READY $n"
# Device 4 is CarPlay in the calls of libjciuiacarplay.so; 5 lets the controller call the Android Auto player.
video() {
    echo "CMUEMU_VIDEO $1 $(dbus-send --address=unix:path=/tmp/dbus_hmi_socket --print-reply --reply-timeout=20000 \
        --dest=com.jci.VIDEOCTRL /com/jci/VIDEOCTRL "com.jci.VIDEOCTRL.$1" int32:$device 2>&1 | tr -s ' \n' ' ')"
}
phone() { /tmp/lab/carplay-screen $give 7100 /tmp/lab/film.h264 "$1" > /tmp/phone.log 2>&1 & phone=$!; }
hangup() { wait "$phone"; echo "CMUEMU_PHONE $? $(grep CARPLAY /tmp/phone.log)"; sleep 3; }
if [ $device = 5 ]; then phone_page androidauto AndroidAutoUI; else carplay_page; fi
phone 90
sleep 2
shot                    # not allowed yet: no film
hangup
video SelectVideoDevice
sleep 3
phone 300
sleep 6
shot                    # the film, through the original player
hangup
phone 300
sleep 4
video DeselectDevice    # what MMUI sends when the driver leaves CarPlay
sleep 3
shot                    # no film again
hangup
video SelectVideoDevice # and back
sleep 3
phone 300
sleep 6
shot
hangup
grep -o 'CARPLAY .*' /tmp/carplay.log
kill -0 "$receiver" && echo CMUEMU_PLAYER_ALIVE
