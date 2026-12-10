# VFIO GPU assignment
Current scripts inspect IOMMU groups and device presence only. Assignment is deliberately not automated: host driver unbinding can remove the host display or storage device. Require validated IOMMU isolation, reset behavior, guest drivers and a recovery plan.
