\# NetPulse



NetPulse is a desktop application for monitoring network devices and checking their connectivity. It keeps track of device status, response time, packet loss, and monitoring history. It also includes a dashboard where users can view network activity and review past results.



The project is built with Python, SQLite, CustomTkinter, and Matplotlib.



\## Features



\### Dashboard

\- View the number of active, online, degraded, and offline devices.

\- Check overall network availability.

\- See recent monitoring activity and device status.

\- Start, stop, and refresh background monitoring.



\### Device Management

\- Add, edit, enable, disable, and archive network devices.

\- Set individual monitoring controls for each device.

\- Keep historical monitoring records even after a device is archived.



\### Connectivity Checker

\- Check the reachability of an IPv4 address or hostname.

\- View the resolved IP address, connection status, latency, and packet loss.

\- Display errors when a connectivity check fails.

\- Run checks without freezing the application window.



\### Monitoring History

\- View previous connectivity checks.

\- Browse records from both active and archived devices.

\- Export monitoring history to CSV.



\### Analytics

\- View monitoring statistics for an individual device or the entire network.

\- Filter results by date, including custom date ranges.

\- Review availability, latency, and packet loss statistics.

\- Display monitoring results through Matplotlib charts.

\- Export analytics data to CSV.



\### Settings

\- Change the monitoring interval, ping timeout, and number of ping attempts.

\- Choose between dark, light, and system themes.

\- Adjust the dashboard refresh interval.

\- Handle invalid settings files without silently replacing their contents.



\### Background Processing

Network checks, monitoring, analytics queries, and CSV exports run in background threads so they do not block the GUI. The application also handles shutdown and prevents outdated analytics results from replacing newer ones.



\## Installation



\*\*Requirements:\*\* Python 3.12 or newer and a desktop environment with Tkinter support.



Clone the repository, open its project directory, and run:



```powershell

python -m venv .venv

.venv\\Scripts\\Activate.ps1

pip install -e ".\[dev]"

```



\## Running NetPulse



Start the desktop application:



```powershell

python -m netpulse

```



You can also use these optional commands:



```powershell

python -m netpulse --version

python -m netpulse --no-gui

```



The `--no-gui` option initializes the application services and database without opening the desktop window.



\## Project Structure



```text

src/netpulse/

├── \_\_main\_\_.py              # Application entry point

├── app.py                   # GUI startup

├── application/             # Application services

│   ├── analytics\_service.py

│   ├── app.py

│   ├── dashboard\_service.py

│   ├── device\_service.py

│   ├── export\_service.py

│   ├── history\_service.py

│   ├── monitoring\_service.py

│   └── settings\_service.py

├── checks/                  # DNS resolution and connectivity checks

├── config/                  # Application configuration

├── core/                    # Data models and validation

├── gui/                     # CustomTkinter interface

│   ├── app.py

│   ├── controllers.py

│   ├── formatters.py

│   ├── theme.py

│   ├── dialogs/

│   ├── views/

│   └── widgets/

├── monitor/                 # Background monitoring

├── storage/                 # SQLite database and repositories

└── utils/                   # Shared utilities

```



\## Running Tests



Run the tests and code-quality checks from the project directory:



```powershell

python -m pytest

python -m ruff check .

python -m ruff format --check .

```



\## Known Limitations



\- \*\*Executable packaging:\*\* Creating a standalone Windows executable is planned for a later milestone.

\- \*\*Connectivity checks:\*\* The checker currently handles one IPv4 address or hostname at a time. Network-range and port scanning are not supported.

\- \*\*Analytics charts:\*\* Chart data presentation still needs further testing and refinement.

\- \*\*Desktop requirement:\*\* The live GUI requires a graphical desktop environment. GUI tests use mocked widgets in headless environments.

