# Sourced by home-run.sh with cmuemu.video, at Home. The original video controller,
# the original CarPlay screen and a test film through the original video sink on
# its default device, as the CarPlay player uses it. No phone takes part.
LD_LIBRARY_PATH=/jci/lib:/usr/lib:/lib /jci/sm/smctl --launch --name jciVideoctrl > /tmp/smctl.log 2>&1
# It starts the camera program, which holds the same video layer until it finds
# no camera. A film started before that can stall both.
n=0
while ! dmesg | grep -q 'mxc_v4l_dqueue() interrupt received' && [ "$n" -lt 40 ]; do sleep 1; n=$((n+1)); done
echo "CMUEMU_CAMERA_GAVE_UP $n"
# The controller starts it again and retries for about 4 s. Sometimes the new one
# keeps the layer although there is no camera: a film then gets no buffers.
sleep 10
for holder in $(fuser /dev/video17 2> /dev/null); do
    echo "CMUEMU_CAMERA_ENDED $(tr '\0' ' ' < /proc/$holder/cmdline)"
    kill -9 "$holder"
    sleep 3
done
grep -q 'jciVideoctrl,SM_SVC_CMD_STARTED' /tmp/smevents.log && echo CMUEMU_VIDEOCTRL_STARTED
# What MMUI sends for a session: the page's application and screen.
phone_page() {
cat > /tmp/screen.js <<EOF
if (!window.labScreen) {
    window.labScreen = 1;
    framework.routeMmuiMsg({msgType: 'transition', enabled: true});
    framework.routeMmuiMsg({msgType: 'ctxtChg', uiaId: '$1', ctxtId: '$2', contextSeq: 901, params: {}});
    framework.routeMmuiMsg({msgType: 'focusStack', appIdList: [{id: '$1'}, {id: 'system'}]});
    framework.routeMmuiMsg({msgType: 'transition', enabled: false});
}
EOF
sleep 8
}
carplay_page() { phone_page carplay CarPlayUI; }
if grep -q cmuemu.carplay /proc/cmdline; then
    . /tmp/lab/carplay-run.sh
    return
fi
film() {
    if grep -q cmuemu.h264 /proc/cmdline; then
        # The elements and options of the CarPlay player, with a file in place of the phone.
        # 400 pictures at 30 per second as well.
        gst-launch filesrc location=/tmp/lab/film.h264 blocksize=1000 ! \
            video/x-h264,width=800,height=480,framerate=30/1 ! vpudec low-latency=1 frame-plus=1 ! \
            mfw_v4lsink disp-width=800 disp-height=480 > /tmp/film.log 2>&1 &
    else
        gst-launch videotestsrc num-buffers="$1" ! video/x-raw-yuv,width=400,height=240,framerate=30/1 ! \
            mfw_v4lsink disp-width=800 disp-height=480 > /tmp/film.log 2>&1 &
    fi
    player=$!
    sleep 6
}
# 400 frames last 13 seconds.
ending() {
    n=0
    while kill -0 "$player" 2> /dev/null && [ "$n" -lt 20 ]; do sleep 1; n=$((n+1)); done
    if kill -0 "$player" 2> /dev/null; then
        echo CMUEMU_FILM_LATE
        tail -n 5 /tmp/film.log
        ps | grep -E "^ *($(fuser /dev/video17 2> /dev/null | tr ' ' '|')) "
        kill -9 "$player"
        return
    fi
    wait "$player"
    echo "CMUEMU_FILM_END $?"
}
if grep -q cmuemu.h264 /proc/cmdline; then
    # Every decoded picture, for the host to compare.
    gst-launch filesrc location=/tmp/lab/motion.h264 blocksize=1000 ! video/x-h264,width=400,height=240,framerate=30/1 ! \
        vpudec low-latency=1 frame-plus=1 output-format=1 ! filesink location=/tmp/motion.yuv > /tmp/motion.log 2>&1 &
    player=$!
    ending
    echo "CMUEMU_H264_MD5 $(md5sum < /tmp/motion.yuv)"
    rm -f /tmp/motion.yuv
fi
film 400
shot                    # Home covers the film
ending
carplay_page
# A half transparent box, as an add-on draws one.
cat > /tmp/screen.js <<'EOF'
if (!window.labBox) {
    window.labBox = document.createElement('div');
    window.labBox.style.cssText = 'position:absolute;z-index:9999;left:600px;top:20px;width:160px;height:80px;background:rgba(255,0,0,0.5)';
    document.body.appendChild(window.labBox);
}
EOF
sleep 5
film 400
shot                    # the film shows through, under the box
ending
