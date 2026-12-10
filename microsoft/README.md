# Microsoft application compatibility

Run `make microsoft-webapps` to create launchers for Word, Excel, PowerPoint, Outlook, OneDrive, Teams, OneNote, SharePoint, Power BI, Power Apps and Power Automate using Edge or Chromium app windows. The user signs in with their own account and subscription; no credentials are stored by AETHER.

No proprietary Microsoft binaries are bundled. PowerShell 7, .NET SDK and Azure CLI should be installed from Microsoft's official Linux repositories for the guest distribution. Windows-only applications require a properly licensed Windows guest or app-specific Wine/Proton validation. Web feature parity is not guaranteed.
