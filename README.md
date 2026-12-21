<<<<<<< HEAD
# NetPulse
=======
NetPulse
>>>>>>> origin/main

**A Python-Based Network Monitoring and Diagnostics Desktop Application**

NetPulse is a desktop application designed to monitor network devices, check connectivity, and analyze network availability. It tracks device status, response time, packet loss, and monitoring history through a graphical interface.

The application provides a centralized dashboard for viewing network activity, managing monitored devices, performing connectivity checks, and reviewing historical monitoring results.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.12+ | Core application logic |
| SQLite | Local database and persistent storage |
| CustomTkinter | Desktop graphical user interface |
| Matplotlib | Data visualization and analytics |
| Pytest | Automated testing |
| Ruff | Code linting and formatting |

## Features

### Dashboard
- View the number of active, online, degraded, and offline devices.
- Monitor overall network availability.
- Review recent monitoring activity and device status.
- Start, stop, and refresh background monitoring.

### Device Management
- Add, edit, enable, disable, and archive network devices.
- Configure individual monitoring controls for each device.
- Preserve historical monitoring records when devices are archived.
- Access records from both active and archived devices.

<<<<<<< HEAD
### Connectivity Checker
- Check the reachability of an IPv4 address or hostname.
- View the resolved IP address and connection status.
- Monitor response time and packet loss.
- Display errors when connectivity checks fail.
- Perform connectivity checks in background threads to keep the interface responsive.
=======
Features
>>>>>>> origin/main

### Monitoring History
- View previously recorded connectivity checks.
- Browse monitoring records from active and archived devices.
- Export monitoring history to CSV.

### Analytics
- View monitoring statistics for individual devices or the entire network.
- Filter monitoring results by date, including custom date ranges.
- Review availability, latency, and packet loss statistics.
- Visualize monitoring results through Matplotlib charts.
- Export analytics data to CSV.

<<<<<<< HEAD
### Settings
- Configure the monitoring interval.
- Adjust ping timeout and the number of ping attempts.
- Choose between dark, light, and system themes.
- Configure the dashboard refresh interval.
- Handle invalid settings files without silently replacing their contents.

### Background Processing

NetPulse uses background threads for network checks, monitoring operations, analytics queries, and CSV exports. This prevents time-consuming operations from blocking the graphical interface.

The application also handles background task shutdown and prevents outdated analytics results from replacing newer requests.

## Installation
=======
Dashboard

- View the number of active, online, degraded, and offline devices.

- Check overall network availability.

- See recent monitoring activity and device status.

- Start, stop, and refresh background monitoring.
>>>>>>> origin/main

### Requirements
- Windows 10 or Windows 11 (recommended).
- Python 3.12 or newer.
- Git.
- Tkinter support for the desktop interface.

### 1. Clone the Repository

<<<<<<< HEAD
Open PowerShell and run:

```powershell
git clone https://github.com/Soraya-ping/NetPulse.git
```
=======
Device Management

- Add, edit, enable, disable, and archive network devices.

- Set individual monitoring controls for each device.

- Keep historical monitoring records even after a device is archived.



Connectivity Checker

- Check the reachability of an IPv4 address or hostname.

- View the resolved IP address, connection status, latency, and packet loss.

- Display errors when a connectivity check fails.

- Run checks without freezing the application window.



Monitoring History

- View previous connectivity checks.

- Browse records from both active and archived devices.

- Export monitoring history to CSV.



Analytics

- View monitoring statistics for an individual device or the entire network.

- Filter results by date, including custom date ranges.

- Review availability, latency, and packet loss statistics.

- Display monitoring results through Matplotlib charts.

- Export analytics data to CSV.



Settings

- Change the monitoring interval, ping timeout, and number of ping attempts.

- Choose between dark, light, and system themes.

- Adjust the dashboard refresh interval.

- Handle invalid settings files without silently replacing their contents.



Background Processing

Network checks, monitoring, analytics queries, and CSV exports run in background threads so they do not block the GUI. The application also handles shutdown and prevents outdated analytics results from replacing newer ones.



Installation



Requirements: Python 3.12 or newer and a desktop environment with Tkinter support.



Clone the repository, open its project directory, and run:



powershell

python -m venv .venv

.venv\\Scripts\\Activate.ps1

pip install -e ".\[dev]"

>>>>>>> origin/main

### 2. Navigate to the Project Directory

```powershell
cd NetPulse
```

<<<<<<< HEAD
### 3. Create a Virtual Environment
=======
Running NetPulse
>>>>>>> origin/main

```powershell
python -m venv .venv
```

### 4. Activate the Virtual Environment

```powershell
.venv\Scripts\Activate.ps1
```

If PowerShell does not allow script execution, you can activate the environment using Command Prompt instead:

```cmd
.venv\Scripts\activate.bat
```

### 5. Install NetPulse and Development Dependencies

```powershell
python -m pip install -e ".[dev]"
```

This installs the application and its required dependencies. The `dev` option also installs the development tools used for testing and code quality checks.

## Running NetPulse

Start the desktop application:

<<<<<<< HEAD
```powershell
python -m netpulse
```

### Optional Commands
=======

powershell

python -m netpulse

>>>>>>> origin/main

Display the application version:

<<<<<<< HEAD
```powershell
python -m netpulse --version
```
=======
powershell

python -m netpulse --version

python -m netpulse --no-gui

>>>>>>> origin/main

Initialize the application services and database without opening the graphical interface:

```powershell
python -m netpulse --no-gui
```

<<<<<<< HEAD
## Running Tests
=======

The --no-gui option initializes the application services and database without opening the desktop window.
>>>>>>> origin/main

NetPulse uses Pytest for automated testing.

### Run All Tests

<<<<<<< HEAD
```powershell
python -m pytest
```
=======
Project Structure
>>>>>>> origin/main

### Run Ruff Linter

```powershell
python -m ruff check .
```

### Check Code Formatting

```powershell
python -m ruff format --check .
```

These commands help verify application behavior, identify potential code issues, and maintain consistent formatting.

## Project Structure

The application follows a modular structure that separates the graphical interface, application services, connectivity checks, monitoring operations, and database components.

<<<<<<< HEAD
```text
=======
text

>>>>>>> origin/main
src/netpulse/
│
├── __main__.py              # Application entry point
├── app.py                   # GUI startup
│
├── application/             # Application services
│   ├── analytics_service.py
│   ├── app.py
│   ├── dashboard_service.py
│   ├── device_service.py
│   ├── export_service.py
│   ├── history_service.py
│   ├── monitoring_service.py
│   └── settings_service.py
│
├── checks/                  # DNS resolution and connectivity checks
├── config/                  # Application configuration
├── core/                    # Data models and validation
│
├── gui/                     # CustomTkinter interface
│   ├── app.py
│   ├── controllers.py
│   ├── formatters.py
│   ├── theme.py
│   ├── dialogs/
│   ├── views/
│   └── widgets/
│
├── monitor/                 # Background monitoring
├── storage/                 # SQLite database and repositories
└── utils/                   # Shared utilities

<<<<<<< HEAD
tests/                       # Automated application tests
```
=======
>>>>>>> origin/main

## Known Limitations

- **Connectivity checks:** The checker currently handles one IPv4 address or hostname at a time. Network-range discovery and port scanning are not supported.
- **ICMP availability:** Connectivity results may be affected by firewall rules or devices that block ping requests.
- **Analytics charts:** Chart presentation and data visualization still require further testing and refinement.
- **Desktop requirement:** The live graphical interface requires a desktop environment with Tkinter support. GUI tests use mocked widgets in headless environments.
- **Windows executable:** A standalone executable is not currently provided as part of the GitHub source installation instructions. The source version can be installed using the steps above.

<<<<<<< HEAD
## Future Improvements
=======
\Running Tests
>>>>>>> origin/main

Potential areas for future development include:

- Network device discovery.
- Expanded network diagnostics.
- Further analytics and visualization improvements.
- Additional monitoring and reporting capabilities.
- Simplified application distribution.

## Repository

GitHub: https://github.com/Soraya-ping/NetPulse

---

<<<<<<< HEAD
**NetPulse** is a personal software development project focused on Python application development, network monitoring, database management, background processing, and desktop application design.
=======
powershell

python -m pytest

python -m ruff check .

python -m ruff format --check .


 Known Limitations



Executable packaging: Creating a standalone Windows executable is planned for a later milestone.

Connectivity checks: The checker currently handles one IPv4 address or hostname at a time. Network-range and port scanning are not supported.

Analytics charts: Chart data presentation still needs further testing and refinement.

Desktop requirement: The live GUI requires a graphical desktop environment. GUI tests use mocked widgets in headless environments.

>>>>>>> origin/main
