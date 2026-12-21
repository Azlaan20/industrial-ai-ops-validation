# Synthetic industrial network guide

## [M-NET-01] Industrial Ethernet and PLC communication loss

Loss of communication between a PLC and remote I/O is commonly caused by a damaged cable, a failed switch port, a duplicate IP address or loss of supply to the I/O station. Record the station name, the link LED state and the diagnostic buffer entry. Intermittent dropouts are recorded with time stamps so they can be compared with other plant events.

## [M-NET-02] Controller and HMI configuration

After a parameter or firmware change, a mismatch between the controller project and the device configuration can prevent an HMI or drive from connecting. Compare the installed version with the approved configuration record. Configuration changes require a documented change request and a backup of the previous version.
