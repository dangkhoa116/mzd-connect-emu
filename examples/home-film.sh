#!/bin/sh
# Stands in for splashplayer: no VPU is modelled. It reports the film as shown
# and ends like the original player. Loops (-l) run until they are stopped.
while [ $# -gt 0 ]; do
    case "$1" in
        -p) shift; : > "$1" ;;
        -l) loop=1 ;;
    esac
    shift
done
sleep 5      # as long as the original intro film
while [ -n "$loop" ]; do sleep 1; done
