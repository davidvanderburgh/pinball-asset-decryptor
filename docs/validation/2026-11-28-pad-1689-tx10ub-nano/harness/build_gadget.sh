#!/bin/bash
# PAD-1685: dummy_hcd + FunctionFS gadget modules from the Spike 2 tree (the card kernel has the gadget core built in).
set -e
W=/var/tmp/pad1685; G2=$HOME/pad1689-gadget; export LD_LIBRARY_PATH=$W/libcompat
CC=$W/tc/gcc-4.9.4-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-
rm -rf $G2; mkdir -p $G2; cd $G2
G=$W/linux/drivers/usb/gadget
ls $G | grep -E "^(dummy_hcd|g_ffs|f_fs|u_fs|functions|composite|configfs)" | head
cp $G/dummy_hcd.c $G/g_ffs.c . 2>/dev/null || true
[ -f $G/f_fs.c ] && cp $G/f_fs.c .
# Test copy only: a Bluetooth controller takes HCI commands as class requests to the DEVICE; let them reach the
# fake chip as interface 0 (later kernels: FUNCTIONFS_ALL_CTRL_RECIP).
perl -0pi -e 's/(	case USB_RECIP_ENDPOINT:
		ret = ffs_func_revmap_ep\(func, le16_to_cpu\(creq->wIndex\)\);
		if \(unlikely\(ret < 0\)\)
			return ret;
		break;
)/$1
	case USB_RECIP_DEVICE:	\/* PAD-1685 test *\/
		if ((creq->bRequestType & USB_TYPE_MASK) != USB_TYPE_CLASS && (creq->bRequestType & USB_TYPE_MASK) != USB_TYPE_VENDOR)
			return -EOPNOTSUPP;
		ret = 0;
		break;
/' f_fs.c
grep -c "PAD-1685 test" f_fs.c
# Test copy only: 3.14's f_fs never sets ep0req_status, so an ep0 data read returns 0 and copies nothing (later
# kernels set it in the completion).
perl -0pi -e 's/(\tstruct ffs_data \*ffs = req->context;\n\n)(\tcomplete_all\(&ffs->ep0req_completion\);)/$1\tffs->ep0req_status = req->status ? req->status : req->actual;\t\/* PAD-1685 test *\/\n$2/' f_fs.c
grep -c "ep0req_status = req->status" f_fs.c
cp $G/*.h . 2>/dev/null || true
cat > Makefile <<'MK'
ccflags-y := -DCONFIG_USB_FUNCTIONFS_GENERIC=1 -I$(srctree)/drivers/usb/gadget
obj-m := dummy_hcd.o g_ffs.o
MK
[ -f f_fs.c ] && grep -q "module_init\|DECLARE_USB_FUNCTION" f_fs.c && echo "obj-m += usb_f_fs.o" >> Makefile && echo "usb_f_fs-y := f_fs.o" >> Makefile
cat Makefile
make -s -C $W/linux ARCH=arm CROSS_COMPILE=$CC M=$G2 modules 2>&1 | grep -E "error|warning: \"|undefined|WARNING" | head -20 || true
ls -la *.ko
cp $W/linux/drivers/usb/gadget/libcomposite.ko . 2>/dev/null && echo "libcomposite from the tree"
mkdir -p /mnt/c/tmp/PAD-1689/out/gadget; cp *.ko /mnt/c/tmp/PAD-1689/out/gadget/
