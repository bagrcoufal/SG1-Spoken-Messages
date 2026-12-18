package main

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"syscall"
	"unsafe"

	webview2 "github.com/jchv/go-webview2"
	"golang.org/x/sys/windows"
)

func showWindow(url string, a *app) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	dir, err := os.UserConfigDir()
	if err != nil {
		return err
	}
	view := webview2.NewWithOptions(webview2.WebViewOptions{
		DataPath:  filepath.Join(dir, "SG1 Spoken Messages Installer", "WebView2"),
		AutoFocus: true,
		WindowOptions: webview2.WindowOptions{
			Title: "SG1 Spoken Messages Installer", Width: 1080, Height: 820, IconId: 1, Center: true,
		},
	})
	if view == nil {
		messageBox(0, "Microsoft WebView2 Runtime is required to open the installer window.", 0x10)
		return errors.New("Could not initialize WebView2")
	}
	defer view.Destroy()
	view.SetSize(560, 480, webview2.HintMin)
	// Nativní tlačítko zavření funguje nezávisle na požadavku HTTP.
	// Při běžící instalaci se vyžaduje potvrzení, protože Pi může mít
	// rozpracovanou transakci, kterou po novém spuštění nabídne Recover.
	user := windows.NewLazySystemDLL("user32.dll")
	setProc := user.NewProc("SetWindowLongPtrW")
	callProc := user.NewProc("CallWindowProcW")
	hwnd := uintptr(view.Window())
	var old uintptr
	callback := syscall.NewCallback(func(window, message, wparam, lparam uintptr) uintptr {
		if message == 0x0010 && a.current().State == "running" {
			if messageBox(window, "An operation may still be running. Quit anyway? Use Recover on the next connection if required.", 0x34) != 6 {
				return 0
			}
		}
		result, _, _ := callProc.Call(old, window, message, wparam, lparam)
		return result
	})
	previous, _, _ := setProc.Call(hwnd, ^uintptr(3), callback) // GWLP_WNDPROC = -4
	old = previous
	view.Navigate(url)
	view.Run()
	return nil
}

func messageBox(hwnd uintptr, text string, flags uintptr) uintptr {
	proc := windows.NewLazySystemDLL("user32.dll").NewProc("MessageBoxW")
	message, _ := windows.UTF16PtrFromString(text)
	title, _ := windows.UTF16PtrFromString("SG1 Spoken Messages Installer")
	result, _, _ := proc.Call(hwnd, uintptr(unsafe.Pointer(message)), uintptr(unsafe.Pointer(title)), flags)
	return result
}
