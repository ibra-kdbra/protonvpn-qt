# Build from the repo: rpmbuild -bb --build-in-place packaging/proton-vpn-qt.spec
# (CI does exactly this); for a release tarball use Source0 below.
Name:           proton-vpn-qt
Version:        0.1.2
Release:        1%{?dist}
Summary:        ProtonVPN Qt: an unofficial Qt client for Proton VPN
License:        GPL-3.0-or-later
URL:            https://github.com/ibra-kdbra/protonvpn-qt
Source0:        %{url}/archive/refs/tags/v%{version}/%{name}-%{version}.tar.gz
BuildArch:      noarch
BuildRequires:  python3-devel

# Proton's own repo (protonvpn-stable-release) provides these. Fedora 44+ is needed: the repos for
# Fedora 41-43 stop at api-core 0.46 / 4.18 / 5.8, older than the 6.x this app drives.
Requires:       (python3-proton-vpn-api-core >= 6.1 with python3-proton-vpn-api-core < 8)
Requires:       python3-proton-keyring-linux
Requires:       python3-pyside6
Requires:       qt6-qtdeclarative
Requires:       qt6-qtsvg
Recommends:     rsms-inter-fonts
Suggests:       proton-vpn-daemon

%description
Unofficial Qt Quick front end for Proton's own Linux libraries
(python3-proton-vpn-api-core): the same sign-in, servers, kill switch and
connections as the official app, with a map of the route. Not made or endorsed by Proton AG.
Does not need the GTK app.

%prep
%setup -q -c -T
%if 0%{?_build_in_place}
%else
tar --strip-components=1 -xzf %{SOURCE0}
%endif

%build

%install
install -d %{buildroot}%{python3_sitelib}
cp -r src/proton_vpn_qt %{buildroot}%{python3_sitelib}/
find %{buildroot}%{python3_sitelib} -name __pycache__ -prune -exec rm -rf {} +
install -Dm755 packaging/proton-vpn-qt %{buildroot}%{_bindir}/proton-vpn-qt
install -Dm644 packaging/proton-vpn-qt.desktop %{buildroot}%{_datadir}/applications/proton-vpn-qt.desktop
install -Dm644 src/proton_vpn_qt/assets/icons/app.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/proton-vpn-qt.svg

%files
%license LICENSE
%{python3_sitelib}/proton_vpn_qt
%{_bindir}/proton-vpn-qt
%{_datadir}/applications/proton-vpn-qt.desktop
%{_datadir}/icons/hicolor/scalable/apps/proton-vpn-qt.svg

%changelog
* Thu Dec 17 2026 ibra-kdbra <135609275+ibra-kdbra@users.noreply.github.com> - 0.1.2-1
- Works with Proton's api-core 7; sign-in finishes a CAPTCHA or email check in the browser
- Map: a country's pin sits on one of its server cities (Canada no longer lit the US)
- Map: the flowing route dashes cost a quarter less CPU per frame
- Settings: Report an issue opens this app's GitHub issues

* Fri Dec 11 2026 ibra-kdbra <135609275+ibra-kdbra@users.noreply.github.com> - 0.1.1-1
- Installer: release files by URL; os-release read without overwriting options
- Packaging: Qt SVG dependency on Arch; tests isolated from the build environment

* Tue Dec 08 2026 ibra-kdbra <135609275+ibra-kdbra@users.noreply.github.com> - 0.1.0-1
- First packaged release
