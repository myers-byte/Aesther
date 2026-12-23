AETHER_CONTROL_VERSION = 0.6.0
AETHER_CONTROL_SITE = $(BR2_EXTERNAL_AETHER_PATH)
AETHER_CONTROL_SITE_METHOD = local
AETHER_CONTROL_LICENSE = MIT
AETHER_CONTROL_DEPENDENCIES = python3
define AETHER_CONTROL_INSTALL_TARGET_CMDS
	$(INSTALL) -d $(TARGET_DIR)/usr/lib/aether
	# Pre-create writable state paths before systemd applies ProtectSystem=strict.
	$(INSTALL) -d -m 0750 $(TARGET_DIR)/var/lib/aether/build $(TARGET_DIR)/var/lib/aether/vms
	cp -a $(AETHER_CONTROL_SITE)/../../src/aether $(TARGET_DIR)/usr/lib/aether/
	$(INSTALL) -D -m 0644 $(AETHER_CONTROL_SITE)/../../ui/index.html $(TARGET_DIR)/usr/share/aether/index.html
	$(INSTALL) -D -m 0644 $(AETHER_CONTROL_SITE)/../../ui/studio.html $(TARGET_DIR)/usr/share/aether/studio.html
	cp -a $(AETHER_CONTROL_SITE)/../../stochastica $(TARGET_DIR)/usr/share/aether/
	$(INSTALL) -D -m 0755 $(AETHER_CONTROL_SITE)/board/aether/rootfs-overlay/usr/bin/aether-control $(TARGET_DIR)/usr/bin/aether-control
	$(INSTALL) -D -m 0644 $(AETHER_CONTROL_SITE)/board/aether/rootfs-overlay/etc/systemd/system/aether-control.service $(TARGET_DIR)/etc/systemd/system/aether-control.service
	$(INSTALL) -D -m 0644 $(AETHER_CONTROL_SITE)/board/aether/rootfs-overlay/etc/systemd/system/qemu-guest-agent.service $(TARGET_DIR)/etc/systemd/system/qemu-guest-agent.service
	$(INSTALL) -d $(TARGET_DIR)/etc/systemd/system/multi-user.target.wants
	ln -sf ../aether-control.service $(TARGET_DIR)/etc/systemd/system/multi-user.target.wants/aether-control.service
	ln -sf ../qemu-guest-agent.service $(TARGET_DIR)/etc/systemd/system/multi-user.target.wants/qemu-guest-agent.service
endef
$(eval $(generic-package))
