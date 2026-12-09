# Allow devices on the local network to reach Folia (TCP port 8600), and nothing else.
#   .\allow-network.ps1          adds the firewall rule (asks for administrator approval)
#   .\allow-network.ps1 -Remove  removes it again
param([switch]$Remove, [int]$Port = 8600)
$name = "Folia PDF (local network only)"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    $args = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Port", $Port)
    if ($Remove) { $args += "-Remove" }
    Start-Process powershell -Verb RunAs -ArgumentList $args -Wait
    exit
}
Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
if (-not $Remove) {
    # LocalSubnet = only addresses on the same network segment as this PC (e.g. 172.16.1.x).
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port `
        -RemoteAddress LocalSubnet -Profile Any | Out-Null
    Write-Host "Firewall rule added: port $Port open to the local network only."
} else {
    Write-Host "Firewall rule removed."
}
