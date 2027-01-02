# The desktop app

The desktop app is the whole TMS in one download. You install it like any other program and open it from your
Applications folder, Start menu or app launcher. There is no Docker, no Terminal and nothing else to install,
and it works without an internet connection.

## Download

| Your computer | Download |
| --- | --- |
| **Mac** with Apple silicon (M1 or later, so most Macs sold since late 2020) | [GehirnTruckOp-mac-arm64.dmg](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-mac-arm64.dmg) |
| **Mac** with an Intel processor | [GehirnTruckOp-mac-x64.dmg](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-mac-x64.dmg) |
| **Windows** 10 or 11 | [GehirnTruckOp-windows-setup.exe](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-windows-setup.exe) |
| **Linux**, Ubuntu or Debian | [GehirnTruckOp-linux-amd64.deb](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-linux-amd64.deb) |
| **Linux**, anything else | [GehirnTruckOp-linux-x86_64.AppImage](https://github.com/carlchah/tms/releases/latest/download/GehirnTruckOp-linux-x86_64.AppImage) |

Not sure which Mac you have? Open the Apple menu and choose **About This Mac**. If it says **Chip: Apple M1** (or M2, M3 and
so on) take the first one. If it says **Processor: Intel** take the second.

Each download is about 200 MB. Every version, with its checksums, is on the
[releases page](https://github.com/carlchah/tms/releases).

## Install it and open it the first time

The app is free and is not signed with a paid Apple or Microsoft certificate, so your computer asks once whether you
trust it. After that first time it opens like any other app.

### Mac

1. Open the `.dmg` you downloaded and drag **GehirnTruckOp** onto **Applications**.
2. Open **GehirnTruckOp** from Applications. macOS shows **"GehirnTruckOp" Not Opened** and says Apple could not verify
   it is free of malware. Choose **Done** (not Move to Trash).
3. Open the Apple menu, then **System Settings**, then **Privacy & Security**. Scroll down to **Security**. It says
   "GehirnTruckOp" was blocked to protect your Mac. Choose **Open Anyway**.
4. Choose **Open Anyway** again in the box that appears, and enter your Mac password or use Touch ID.

The Open Anyway button is only there for about an hour after step 2. If it has gone, open the app again and go back to step 3.

### Windows

1. Run `GehirnTruckOp-windows-setup.exe`. Your browser may first say the file is not commonly downloaded; choose **Keep**.
2. A blue box says **Windows protected your PC**. Choose **More info**, then **Run anyway**.
3. It installs for your user only, without asking for an administrator password, and opens by itself. A shortcut is put
   on the desktop and in the Start menu.

Some Windows 11 computers have **Smart App Control** switched on, which blocks every unsigned app and has no Run anyway
button. If you see "Smart App Control blocked an app that may be unsafe", use the [online version](https://gehirn.cc/tms)
instead, or switch Smart App Control off under **Windows Security > App & browser control > Smart App Control settings**.

### Linux

On Ubuntu or Debian, double-click the `.deb` and choose **Install**, or run `sudo apt install ./GehirnTruckOp-linux-amd64.deb`.
GehirnTruckOp then shows up among your apps.

Anywhere else, use the AppImage: right-click the file, open **Properties**, tick **Allow executing file as program**, and
double-click it. From a terminal that is `chmod +x GehirnTruckOp-linux-x86_64.AppImage && ./GehirnTruckOp-linux-x86_64.AppImage`.
An AppImage needs FUSE, which some systems leave out (`sudo apt install libfuse2t64`, or `libfuse2` on older releases).
On Ubuntu 24.04 and later, prefer the `.deb`: Ubuntu's sandbox rule stops AppImages of this kind from starting.

## Using it

Choose **Try the demo without an account** and you are in a working carrier: trucks on the map, two weeks of orders, the
planner, the what-if lab. Or create an account; it is kept on your computer like everything else.

Everything works as it does online, with these differences:

- **Your work stays on your computer.** None of it is sent anywhere. Close the app and open it again tomorrow and the
  clock, the orders and your sign-in are where you left them. The app uses the internet for two things only: asking
  GitHub whether a newer version exists, and fetching weather alerts if you switch **Real weather** on.
- **A demo is kept until you leave it.** Online, an unused demo is removed after a day. Here it stays until you choose
  **Leave** (the app asks first). To keep it for good, choose **Save to an account**.
- **Links open on your computer only.** Tracking links, customer invites and driver links point at your own computer, so
  sending one to somebody else will not work. Use **Preview their screen** to see what a driver or customer sees. To
  share real links with other people, use the online version or host it yourself.
- **The what-if lab runs on your computer's processor**, which is usually much faster than the free online server.
- **Real weather** is the one feature that needs the internet. Switched off, or offline, the simulated weather is used.
  Anything else you click that lives on the web, such as a link to this guide, opens in your own browser.

The **File** menu has **Show where my data is kept** and **Show the log**.

## Where your data is kept

| System | Folder |
| --- | --- |
| Mac | `~/Library/Application Support/GehirnTruckOp` |
| Windows | `%APPDATA%\GehirnTruckOp` |
| Linux | `~/.config/GehirnTruckOp` |

The `data` folder inside holds one database file (`tms.db`) and the saved what-if results. To back everything up, quit the
app and copy that folder. To move to another computer, copy it to the same place there.

## Updating

The app checks for a newer version when it starts, if the computer is online, and tells you when there is one
(**Help > Check for a newer version**, or the **GehirnTruckOp** menu on a Mac, checks on demand). Download the new installer
and install it over the old one. Your data is not touched. On a Mac you go through **Open Anyway** once more for each new version.

## Removing it

- **Mac:** drag GehirnTruckOp from Applications to the Trash.
- **Windows:** **Settings > Apps > Installed apps**, find GehirnTruckOp, choose **Uninstall**.
- **Linux:** `sudo apt remove gehirntruckop`, or delete the AppImage.

Your data folder is left in place in case you install the app again. Delete the folder in the table above to remove it too.

## If something goes wrong

- **"GehirnTruckOp is damaged and can't be opened" on a Mac.** The download was cut short or changed on the way. Delete it
  and download it again.
- **"The TMS could not start."** The box shows the last lines of the log. **Try again** usually works; if it does not, choose
  **Show the log** and open an issue with that file attached.
- **The map is blank with a note about graphics.** The computer has graphics acceleration switched off. Every other screen works.
- **Trucks on the map move in steps instead of gliding.** The computer has no usable graphics card, which is common on
  virtual machines and remote desktops. The app notices and redraws the map every two seconds, so the processor stays
  free for planning and what-if runs.
- **"GehirnTruckOp is already open."** Another copy is using your data. Use that window, or quit it first.

## Why your computer warns about it

Apple and Microsoft show no warning for apps whose maker pays for a certificate and has each version checked. This is a free,
open project and does not do that yet, so you see the warning once. Nothing is hidden: the installers are built from this
repository by [a public workflow](../.github/workflows/desktop.yml), which also starts each one and runs a self-test (sign in,
plan truckloads with both solvers, run a what-if, open a tracking page) before publishing it.

To remove the warnings, the project would need an Apple Developer Program membership (99 US dollars a year, for the Mac) and a
Windows code-signing service (Microsoft's Artifact Signing was about 10 US dollars a month when this was written). Both are
paid and both check the identity of whoever signs up. The build is laid out so that adding them later means storing the
credentials as repository secrets and a few lines in the workflow.

## For developers

How the app is put together, how to run it from source and how to build the installers yourself: [desktop/README.md](../desktop/README.md).
