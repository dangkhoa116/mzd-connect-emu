"""Pinned CMU150 original UIA setting semantics, independent of the preview."""
import re

# navi2IHU's setting 4 is not the GUI Navigation switch; 5 is brightness.
NUMERIC = {'height':(1,-13,13), 'brightness_mode':(2,0,1),
           'calibration':(3,-2,2), 'brightness':(5,-20,20), 'rotation':(6,-3,3), 'variant':(None,0,2)}


def request(setting='status', enabled=None, value=None):
    if setting in ('status','reset'):
        if enabled is not None or value is not None:raise ValueError('Status/reset takes no value')
        return 'hud_settings '+setting
    if setting in ('display','navigation'):
        if type(enabled) is not bool or value is not None:raise ValueError('Use boolean enabled for display/navigation')
        return 'hud_settings '+setting+' '+('on' if enabled else 'off')
    if setting not in NUMERIC:raise ValueError('Unknown HUD setting')
    _,low,high=NUMERIC[setting]
    if enabled is not None or type(value) is not int or not low<=value<=high:
        raise ValueError(f'{setting} requires an integer {low}..{high}')
    word=('manual' if value else 'auto') if setting=='brightness_mode' else str(value)
    return 'hud_settings '+setting+' '+word


def parse(reply, setting='status', enabled=None, value=None):
    def field(name, pattern):
        matches=re.findall(r'^HUD_SETTINGS_'+name+r' ('+pattern+r')$',reply,re.M)
        if len(matches)!=1:raise ValueError('Original HUD reply missing/duplicate '+name+' readback')
        return matches[0]
    raw={str(i):int(field('RAW_'+str(i),r'[0-9]{1,5}')) for i in range(7)}
    display=int(field('DISPLAY','[01]'))
    navigation=int(field('NAVIGATION','[12]'))
    if raw['0']!=display:raise ValueError('Display getter differs from raw setting 0')
    if not (0<=raw['1']<=27 and raw['2'] in (0,1) and raw['3']<=4 and raw['5']<=40 and raw['6']<=6):
        raise ValueError('Original HUD settings outside the pinned profile')
    controls={'height':14-raw['1'] if raw['1'] else None,
              'brightness_mode':raw['2'],'calibration':raw['3']-2,
              'brightness':raw['5']-20,'rotation':raw['6']-3}
    states={'display':display==0,'navigation':navigation==1}
    variant=int(field('VARIANT','[012]'))
    if setting in states and states[setting]!=enabled:
        raise ValueError('Original HUD setting readback differs from request')
    if setting in controls and controls[setting]!=value:
        raise ValueError('Original HUD control readback differs from request')
    if setting=='variant' and variant!=value:raise ValueError('Original HUD variant readback differs from request')
    return {'source':'original jcinavi and settings/HUD/NavigationSignal getters/setters',
            'setting':setting,'requested_enabled':enabled,'requested_value':value,
            'readback':{'display':display,'navigation':navigation},
            'enabled':states,'raw_settings':raw,'controls':controls,'variant':variant,
            'variant_name':('chud-mono','chud-color','whud-color')[variant],
            'installed':field('INSTALLED_VALUE','true|false')=='true',
            'control_allowed':int(field('CONTROL_VALUE','[01]')),
            'reply':reply,'physical_hud_verified':False}
