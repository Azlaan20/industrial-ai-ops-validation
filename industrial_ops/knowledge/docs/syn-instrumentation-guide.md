# Synthetic instrumentation guide

## [M-SENSOR-01] Sensor validation

Sensor calibration drift RTD temperature pressure transmitter measurement mismatch offset. Compare measurement against calibrated reference and record timestamp, equipment tag and measurement uncertainty. Qualified staff approve any recalibration.

## [M-SENSOR-02] Signal and network integrity

PLC sensor intermittent data acquisition Modbus OPC UA packet loss checksum stale data telemetry missing values. Validate timestamps, network health and device diagnostics. Never overwrite measured values with fabricated readings.
