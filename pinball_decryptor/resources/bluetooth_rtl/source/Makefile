# PAD-1685/PAD-1689: btusb with Realtek set-up, for the Spike 2 kernel 3.14.28_1.0.0_ga-wandboard+g08f5291.
obj-m := btusb.o
btusb-objs := btusb_main.o btrtl.o
ccflags-y := -DCONFIG_BT_RTL=1 -include $(src)/btrtl_compat.h
