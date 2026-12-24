static const struct wl_interface wl_ivi_interface;
static const struct wl_interface wl_ivi_animation_group_interface;
static const struct wl_interface wl_ivi_shell_interface;
static const struct wl_interface wl_ivi_input_shell_interface;
static const struct wl_interface wl_ivi_screenshot_interface;
static const struct wl_interface wl_ivi_observer_interface;
static const struct wl_interface *wl_ivi_requests0_types[]={&wl_surface_interface,NULL};
static const struct wl_message wl_ivi_requests[]={
{"register_surface","os",wl_ivi_requests0_types},
};
static const struct wl_interface wl_ivi_interface={"wl_ivi",1,1,wl_ivi_requests,0,NULL};
static const struct wl_interface *wl_ivi_animation_group_requests4_types[]={NULL};
static const struct wl_interface *wl_ivi_animation_group_requests5_types[]={NULL,NULL,NULL,NULL,NULL,NULL,NULL};
static const struct wl_interface *wl_ivi_animation_group_requests6_types[]={NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL};
static const struct wl_message wl_ivi_animation_group_requests[]={
{"start","",NULL},
{"stop","",NULL},
{"finish","",NULL},
{"destroy","",NULL},
{"add_trigger","u",wl_ivi_animation_group_requests4_types},
{"animate_scalar","suuufuu",wl_ivi_animation_group_requests5_types},
{"animate_cubicbezier2d","suuuffffffuu",wl_ivi_animation_group_requests6_types},
};
static const struct wl_interface *wl_ivi_animation_group_events0_types[]={NULL,NULL};
static const struct wl_interface *wl_ivi_animation_group_events1_types[]={NULL,NULL,NULL,NULL};
static const struct wl_message wl_ivi_animation_group_events[]={
{"trigger","uu",wl_ivi_animation_group_events0_types},
{"error","usus",wl_ivi_animation_group_events1_types},
};
static const struct wl_interface wl_ivi_animation_group_interface={"wl_ivi_animation_group",1,7,wl_ivi_animation_group_requests,2,wl_ivi_animation_group_events};
static const struct wl_interface *wl_ivi_shell_requests0_types[]={&wl_ivi_animation_group_interface};
static const struct wl_interface *wl_ivi_shell_requests1_types[]={&wl_seat_interface,NULL};
static const struct wl_interface *wl_ivi_shell_requests2_types[]={&wl_ivi_screenshot_interface,NULL};
static const struct wl_interface *wl_ivi_shell_requests3_types[]={&wl_ivi_observer_interface,NULL,NULL};
static const struct wl_interface *wl_ivi_shell_requests4_types[]={&wl_ivi_screenshot_interface,&wl_output_interface};
static const struct wl_message wl_ivi_shell_requests[]={
{"create_animation_group","n",wl_ivi_shell_requests0_types},
{"set_keyboard_focus","o?s",wl_ivi_shell_requests1_types},
{"surface_snapshot","ns",wl_ivi_shell_requests2_types},
{"observe","nsu",wl_ivi_shell_requests3_types},
{"output_snapshot","no",wl_ivi_shell_requests4_types},
};
static const struct wl_interface *wl_ivi_shell_events0_types[]={NULL};
static const struct wl_interface *wl_ivi_shell_events1_types[]={NULL};
static const struct wl_message wl_ivi_shell_events[]={
{"surface_registered","s",wl_ivi_shell_events0_types},
{"surface_deregistered","s",wl_ivi_shell_events1_types},
};
static const struct wl_interface wl_ivi_shell_interface={"wl_ivi_shell",1,5,wl_ivi_shell_requests,2,wl_ivi_shell_events};
static const struct wl_interface *wl_ivi_input_shell_requests0_types[]={NULL,NULL};
static const struct wl_interface *wl_ivi_input_shell_requests1_types[]={NULL,NULL};
static const struct wl_message wl_ivi_input_shell_requests[]={
{"disconnect","ss",wl_ivi_input_shell_requests0_types},
{"connect","ss",wl_ivi_input_shell_requests1_types},
};
static const struct wl_interface wl_ivi_input_shell_interface={"wl_ivi_input_shell",1,2,wl_ivi_input_shell_requests,0,NULL};
static const struct wl_interface *wl_ivi_screenshot_events0_types[]={NULL,NULL,NULL,NULL,NULL,NULL};
static const struct wl_message wl_ivi_screenshot_events[]={
{"done","huiiiu",wl_ivi_screenshot_events0_types},
};
static const struct wl_interface wl_ivi_screenshot_interface={"wl_ivi_screenshot",1,0,NULL,1,wl_ivi_screenshot_events};
static const struct wl_message wl_ivi_observer_requests[]={
{"destroy","",NULL},
};
static const struct wl_interface *wl_ivi_observer_events0_types[]={NULL,NULL,NULL,NULL};
static const struct wl_interface *wl_ivi_observer_events1_types[]={NULL};
static const struct wl_message wl_ivi_observer_events[]={
{"attached","iiii",wl_ivi_observer_events0_types},
{"frame","u",wl_ivi_observer_events1_types},
};
static const struct wl_interface wl_ivi_observer_interface={"wl_ivi_observer",1,1,wl_ivi_observer_requests,2,wl_ivi_observer_events};