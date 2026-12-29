# Third-party software in the bundled packages

rfi-heatmap itself is MIT licensed. The Windows packages and the AppImage also contain
unmodified builds of the programs below, taken from [conda-forge](https://conda-forge.org),
each under its own licence. Source code is at the address shown.

| Component | Licence | Source |
|---|---|---|
| Python | PSF | https://www.python.org |
| NumPy, OpenBLAS | BSD-3-Clause | https://github.com/numpy/numpy, https://github.com/OpenMathLib/OpenBLAS |
| aiohttp | Apache-2.0 | https://github.com/aio-libs/aiohttp |
| PyYAML | MIT | https://github.com/yaml/pyyaml |
| PyInstaller bootloader | GPL-2.0 with exception | https://github.com/pyinstaller/pyinstaller |
| SoapySDR | BSL-1.0 | https://github.com/pothosware/SoapySDR |
| SoapyRTLSDR, SoapyHackRF, SoapyAirspy, SoapyAirspyHF | MIT | https://github.com/pothosware |
| librtlsdr | GPL-2.0-or-later | https://gitea.osmocom.org/sdr/rtl-sdr |
| libhackrf, hackrf_info, hackrf_sweep | BSD-3-Clause / GPL-2.0-or-later | https://github.com/greatscottgadgets/hackrf |
| libairspy, libairspyhf | BSD-3-Clause / GPL | https://github.com/airspy |
| FFTW | GPL-2.0-or-later | https://www.fftw.org |
| libusb | LGPL-2.1-or-later | https://github.com/libusb/libusb |

Leaflet (BSD-2-Clause, https://leafletjs.com) is in every package, including the .deb.

The SDRplay API is not included because its licence does not allow it.
