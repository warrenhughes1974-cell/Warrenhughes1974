# Domi Quiz

A Windows desktop quiz for Domi's intro biology final. Questions keep coming until she quits. The built-in bank follows the professor's topic weights, and lecture slides are mixed in when they match an exam topic.

## Run from source

```bat
py -3 domi_quiz.py
```

Python 3.10 or newer is required. Tkinter comes with the official Windows installer.

## Build a Desktop app

Double-click `build.bat` from this folder. It finds Python (`py -3`, then `python`), installs `requirements.txt`, builds `Domi Quiz.exe` with PyInstaller, copies that file to the real Desktop (including an OneDrive Desktop), and deletes the `build` folder and the spec file.

## Lecture slides

On launch, and when you press **Reload slides**, the app reads `.pptx` and `.ppt` files in:

- your Downloads folder
- OneDrive Downloads, when that folder exists
- a `slides` folder next to the app or this script

Old `.ppt` files are converted with PowerPoint on Windows. If a file cannot be read, its name is listed under the score and the quiz continues on the built-in bank.

## Keys

Press **1-4** or **A-D** to answer. A correct answer moves on by itself after the short celebration. A wrong answer stays until you press **Enter** or **Next question**. **Show topic scores** opens a separate window.
