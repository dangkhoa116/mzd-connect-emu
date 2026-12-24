"""Extract the Mazda Connect HMI (/jci/gui) and its UI font from a cmu-collect jci-full.tar.

    python setup_gui.py [path/to/jci-full.tar]

The files land in hmi_lab/rootfs/jci/gui. They are Mazda/JCI's, copied from the
owner's own car; keep rootfs/ out of any public repo.
"""
import os
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEST = os.path.join(HERE, "rootfs")


def main():
    if len(sys.argv) != 2:
        print("Usage: python hmi_lab/setup_gui.py /path/to/jci-full.tar")
        return 2
    tar_path = sys.argv[1]
    if not os.path.isfile(tar_path):
        print("jci-full.tar not found: %s" % tar_path)
        return 1
    n = 0
    with tarfile.open(tar_path) as tar:
        for m in tar:
            name = m.name.lstrip("./")
            # The HMI plus the car's Latin UI font (Tipperary), for true-to-car text.
            wanted = name.startswith("jci/gui/") or (
                name.startswith("jci/fonts/Tipperary") and name.endswith(".ttf"))
            if not wanted or not (m.isfile() or m.isdir()):
                continue
            # Some names in the tree contain characters Windows can't store.
            if any(c in name for c in '<>:"|?*'):
                continue
            tar.extract(m, DEST, filter="data")
            n += 1
    print("extracted %d entries into %s" % (n, os.path.join(DEST, "jci", "gui")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
