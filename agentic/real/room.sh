#!/bin/bash
# room.sh FOLDER SECONDS COMMAND...: a command alone with FOLDER, on Linux, started by root. Inside it is nobody, and FOLDER is
# /home/agent/workspace. No network, no other folder of this machine, a limit of memory, of processes, of file size and of time.
# TOOLS: a folder shown as /opt, for reading only. MEMORY: in bytes, 2 GB by itself.
W=$1; S=$2; shift 2
exec unshare --net --mount --pid --ipc --uts --fork --kill-child -- /bin/bash -c '
set -e
W=$0; S=$1; shift
R="$W.root"; mkdir -p "$R" "$W.tmp"; chmod 1777 "$W.tmp"; mount -t tmpfs -o size=300m none $R
mkdir -p $R/usr $R/etc $R/proc $R/dev $R/tmp $R/home/agent/workspace
mount --bind /usr $R/usr; mount -o remount,bind,ro $R/usr
for l in bin lib lib64 sbin; do ln -s usr/$l $R/$l; done
mkdir $R/etc/alternatives; mount --bind /etc/alternatives $R/etc/alternatives; mount -o remount,bind,ro $R/etc/alternatives
mkdir $R/named; ln -s /usr/bin/python3 $R/named/python
mount -t proc none $R/proc
for d in null zero urandom random; do touch $R/dev/$d; mount --bind /dev/$d $R/dev/$d; done
mount --bind "$W.tmp" $R/tmp
mount --bind "$W" $R/home/agent/workspace
if [ -n "$TOOLS" ]; then mkdir $R/opt; mount --bind "$TOOLS" $R/opt; mount -o remount,bind,ro $R/opt; fi
cd /
exec chroot $R /usr/bin/env -i PATH=/named:/usr/bin HOME=/home/agent LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 /usr/bin/setpriv --reuid 65534 --regid 65534 --clear-groups --no-new-privs --bounding-set -all \
  /usr/bin/prlimit --data=${MEMORY:-2000000000} --nproc=256 --fsize=200000000 --core=0 /usr/bin/bash -c "cd /home/agent/workspace; exec timeout -k 2 \$0 \"\$@\"" "$S" "$@"
' "$W" "$S" "$@"
