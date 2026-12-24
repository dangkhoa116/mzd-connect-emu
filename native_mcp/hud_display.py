"""HUD presentation from received guidance and original OEM setting readbacks.

The preview gates its navigation layer as a whole. This is a declared
display policy; the physical ECU's independent TSR/ADAS layers are not inputs
to this navigation receiver and must not be invented from these packets.
"""
import copy


def presentation(guidance, settings=None):
    reason='visible'
    if settings is not None:
        if not settings['installed']:reason='hud_absent'
        elif not settings['enabled']['display']:reason='hud_off'
        elif not settings['enabled']['navigation']:reason='navigation_off'
    if reason=='visible':
        if guidance is None:reason='waiting_for_guidance'
        elif guidance['clear']:reason='cleared'
    return {'visible':reason=='visible','reason':reason,
            'guidance':copy.deepcopy(guidance) if reason=='visible' else None,
            'settings_verified':settings is not None,
            'policy':'cmu150-navigation-layer',
            'physical_ecu_gating_verified':False}
