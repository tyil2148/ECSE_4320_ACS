# Read-only host snapshot. The Linux runner invokes this through WSL interop.
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$battery = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
[ordered]@{
    windows = $os.Caption
    build = $os.BuildNumber
    architecture = $os.OSArchitecture
    visibleRamKiB = $os.TotalVisibleMemorySize
    processor = $cpu.Name
    cores = $cpu.NumberOfCores
    logicalProcessors = $cpu.NumberOfLogicalProcessors
    powerScheme = ((powercfg.exe /getactivescheme) -join ' ')
    batteryStatusCode = $battery.BatteryStatus
} | ConvertTo-Json -Compress
