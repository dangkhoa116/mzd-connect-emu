#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Live OEM D-Bus request preview; original VIP output is a separate source."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_mcp.hud_tap import (MSG1_MEMBER,MSG2_MEMBER,MSG1_IFACE,MSG2_IFACE,
    MATCH_RULES,MERGE_WINDOW_S,parse_blocks,merge_pairs,monitor_command,main)
if __name__=='__main__':main()
