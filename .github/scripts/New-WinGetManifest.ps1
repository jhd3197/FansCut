param(
    [Parameter(Mandatory)]
    [ValidatePattern('^v[0-9]+\.[0-9]+\.[0-9]+$')]
    [string]$Tag,
    [Parameter(Mandatory)]
    [string]$Destination
)

$ErrorActionPreference = 'Stop'
$version = $Tag.Substring(1)
$repo = 'jhd3197/FansCut'
$url = "https://github.com/$repo"
$name = "FansCut.main.$version.win-x64-installer.exe"
$release = gh api "repos/$repo/releases/tags/$Tag" | ConvertFrom-Json
if ($LASTEXITCODE -or $release.tag_name -cne $Tag -or $release.draft -or $release.prerelease) {
    throw "Expected a published stable release for $Tag"
}
$asset = $release.assets | Where-Object name -CEQ $name
$installer = "$url/releases/download/$Tag/$name"
if ($asset.browser_download_url -cne $installer -or $asset.digest -notmatch '^sha256:[0-9a-f]{64}$') {
    throw "Missing installer or SHA-256 digest for $installer"
}
$hash = $asset.digest.Substring(7).ToUpperInvariant()
$id = 'jhd3197.FansCut'
New-Item -ItemType Directory -Path $Destination -ErrorAction Stop | Out-Null

@"
# yaml-language-server: `$schema=https://aka.ms/winget-manifest.version.1.28.0.schema.json

PackageIdentifier: $id
PackageVersion: $version
DefaultLocale: en-US
ManifestType: version
ManifestVersion: 1.28.0
"@ | Set-Content "$Destination/$id.yaml" -Encoding utf8NoBOM

@"
# yaml-language-server: `$schema=https://aka.ms/winget-manifest.defaultLocale.1.28.0.schema.json

PackageIdentifier: $id
PackageVersion: $version
PackageLocale: en-US
Publisher: FansCut
PublisherUrl: $url
PublisherSupportUrl: $url/issues
PackageName: FansCut
PackageUrl: $url
License: MIT
LicenseUrl: $url/blob/$Tag/LICENSE
ShortDescription: Create custom cuts of films and shows from your own video files.
Description: FansCut runs locally and opens in your browser. Trim scenes, skip recaps and openings, or join episodes into a movie while keeping the original files intact.
Moniker: fanscut
Tags:
  - movies
  - video
  - video-editing
ReleaseNotesUrl: $url/releases/tag/$Tag
ManifestType: defaultLocale
ManifestVersion: 1.28.0
"@ | Set-Content "$Destination/$id.locale.en-US.yaml" -Encoding utf8NoBOM

# Inno defaults to Program Files, where FansCut cannot write its settings.
# Marcarr v0.3.6 adds a second closing brace to the supplied AppId. Keep
# the literal uninstall key used by the released installer for upgrades.
@"
# yaml-language-server: `$schema=https://aka.ms/winget-manifest.installer.1.28.0.schema.json

PackageIdentifier: $id
PackageVersion: $version
InstallerType: inno
Scope: user
InstallerSwitches:
  Custom: /CURRENTUSER
UpgradeBehavior: install
ProductCode: '{2c5575b8-30aa-43e0-99d0-89fc3fa64f81}}_is1'
Installers:
  - Architecture: x64
    InstallerUrl: $installer
    InstallerSha256: $hash
ManifestType: installer
ManifestVersion: 1.28.0
"@ | Set-Content "$Destination/$id.installer.yaml" -Encoding utf8NoBOM
