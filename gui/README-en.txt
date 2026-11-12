MirrorDesk 1.2.0
Bilingual (English/Persian) Android screen mirroring and control for Windows
Based on scrcpy 5.0.1

------------------------------------------------------------
QUICK START
------------------------------------------------------------
1) Run MirrorDesk.exe. (Do not move the executable out of its
   folder; scrcpy.exe, adb.exe and the DLLs must stay beside it.)
   If you have the installer, run MirrorDesk-Setup-x64.exe first;
   it creates a desktop shortcut.
2) On the Android phone:
   - Tap Settings > About phone > Build number several times to
     enable Developer options.
   - In Developer options, turn on "USB debugging".
3) Connect the USB cable and confirm the "Allow USB debugging"
   prompt on the phone. On some Xiaomi phones you may also need
   "USB debugging (Security settings)".
4) Once the phone is detected, MirrorDesk connects automatically
   and the phone screen appears inside the same window.

Manual connection and advanced options:
   MirrorDesk.exe --connect
   MirrorDesk.exe --connect -- --no-audio

------------------------------------------------------------
WINDOW LAYOUT
------------------------------------------------------------
The window is narrow and phone-shaped so it can stay open beside
your other apps. The slim sidebar sits right next to the phone:
  Power button  => connect or disconnect the phone
  Back/Home/Recents => Android navigation keys
  Gear          => Settings (device, video quality, behavior, companion)
  Folder        => Phone file manager (browse, download, upload)
  Terminal      => Program log
  Info          => About

- The Device section at the top of Settings lets you pick a device,
  refresh the list, and connect or disconnect.
- The main area shows the phone screen after connecting; before
  that it displays "Waiting for connection".
- You can resize the window from its edges; size and position are
  saved for the next run.
- When the phone rotates, the window switches between portrait and
  landscape profiles automatically and keeps the phone centered.
- To type or paste into the phone, click the phone surface so it
  receives keyboard focus.

------------------------------------------------------------
TYPING
------------------------------------------------------------
Keep the keyboard mode on SDK (the default). MirrorDesk installs
its companion helper on the phone and automatically enables its
Unicode keyboard. On exit, the phone's original keyboard is
restored. If the keyboard was not switched, use "Restore keyboard"
in Settings.

------------------------------------------------------------
CLIPBOARD (TEXT, IMAGES, VIDEO, FILES)
------------------------------------------------------------
While the phone surface is focused:
  Ctrl+V  => paste Windows clipboard content into the phone
  Ctrl+C  => copy the selected phone text to Windows
  Ctrl+X  => cut

Images, videos and other files can be pasted too: copy them in
Windows Explorer (or take a screenshot) and press Ctrl+V over the
phone surface, then paste again inside a chat app such as Telegram.
Large files may take a moment; progress is shown in the log.

------------------------------------------------------------
SCROLLING, GAMES AND GALLERIES: MOUSE WHEEL
------------------------------------------------------------
The mouse wheel scrolls lists, chats, contacts and any other
scrollable view in the phone normally.
To zoom (games such as Clash of Clans, galleries, maps), hold
Ctrl and turn the wheel over the phone surface:
  Ctrl + wheel up    => zoom in (pinch out gesture)
  Ctrl + wheel down  => zoom out (pinch in gesture)
Enable "Ctrl + mouse wheel zooms; plain wheel scrolls" in
Settings to use this behavior.

------------------------------------------------------------
USEFUL SCRCPY SHORTCUTS
------------------------------------------------------------
  Alt+H        Home
  Alt+B        Back
  Alt+S        App switcher
  Alt+P        Power (screen on/off)
  Alt+O        Turn the phone display off
  Alt+F        Fullscreen
  Alt+Up/Down  Volume up/down
  Alt+M        Phone menu

------------------------------------------------------------
TROUBLESHOOTING
------------------------------------------------------------
- "Unauthorized": in Developer options tap "Revoke USB debugging
  authorizations", then reconnect the cable.
- If adb is not found, make sure adb.exe sits next to the program.
- Black screen: wake the phone and unlock it.
- If the video does not embed in the main window, MirrorDesk opens
  a separate phone window; use "Show phone window" to bring it up.
- If it does not connect automatically, check "Auto connect" in
  Settings and press the Connect button.
- For detailed diagnostics, add --verbosity=debug to the scrcpy
  launch arguments.

------------------------------------------------------------
LICENSE
------------------------------------------------------------
scrcpy is released under the Apache License 2.0. The LICENSE file
is included in this folder.
