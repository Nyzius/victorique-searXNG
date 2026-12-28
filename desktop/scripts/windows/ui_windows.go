package main

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"syscall"
	"unsafe"
)

var user = syscall.NewLazyDLL("user32.dll")
var kernel = syscall.NewLazyDLL("kernel32.dll")

//go:uintptrescapes
func call(name string, args ...uintptr) uintptr {
	r, _, _ := user.NewProc(name).Call(args...)
	return r
}
func ptr(s string) *uint16    { p, _ := syscall.UTF16PtrFromString(s); return p }
func set(h uintptr, s string) { call("SetWindowTextW", h, uintptr(unsafe.Pointer(ptr(s)))) }

type windowClass struct {
	style                              uint32
	proc                               uintptr
	classExtra, windowExtra            int32
	instance, icon, cursor, background uintptr
	menu, name                         *uint16
}
type msg struct {
	hwnd    uintptr
	message uint32
	w, l    uintptr
	time    uint32
	x, y    int32
	private uint32
}

var instance, window, status, action, login, font uintptr
var boxes = map[string]uintptr{}
var busy, ready bool

type update struct {
	message string
	done    bool
	err     error
}

var events = make(chan update, 64)

func send(event update) { events <- event; call("PostMessageW", window, 0x8001, 0, 0) }
func widget(kind, title string, style, x, y, width, height, id uintptr) uintptr {
	h := call("CreateWindowExW", 0, uintptr(unsafe.Pointer(ptr(kind))), uintptr(unsafe.Pointer(ptr(title))),
		0x50000000|style, x, y, width, height, window, id, instance, 0)
	call("SendMessageW", h, 0x30, font, 1)
	return h
}
func alert(s string) {
	call("MessageBoxW", window, uintptr(unsafe.Pointer(ptr(s))), uintptr(unsafe.Pointer(ptr("Victorique"))), 0x10)
}
func check(key, label string, y uintptr, checked bool) {
	h := widget("BUTTON", label, 0x10003, 24, y, 510, 26, uintptr(20+len(boxes)))
	if checked {
		call("SendMessageW", h, 0xf1, 1, 0)
	}
	boxes[key] = h
}
func begin() {
	options := []string{}
	selectedBackend := false
	for key, h := range boxes {
		if call("SendMessageW", h, 0xf0, 0, 0) == 1 {
			options = append(options, "--"+key)
			if key == "small" || key == "coder" || key == "large" || key == "vision" || key == "llama" || key == "codex" {
				selectedBackend = true
			}
		}
	}
	if !selectedBackend {
		alert("Selecione um modelo ou o Codex.")
		return
	}
	for _, h := range boxes {
		call("EnableWindow", h, 0)
	}
	busy = true
	call("EnableWindow", action, 0)
	set(action, "Instalando…")
	go func() {
		err := install(options, func(s string) { send(update{message: s}) })
		send(update{done: true, err: err})
	}()
}
func finish(err error) {
	busy = false
	call("EnableWindow", action, 1)
	if err != nil {
		for _, h := range boxes {
			call("EnableWindow", h, 1)
		}
		set(action, "Tentar novamente")
		set(status, "Instalação interrompida. Consulte setup.log na pasta da Victorique.")
		alert(fmt.Sprintf("%v\nDetalhes em %s", err, local("setup.log")))
		return
	}
	ready = true
	set(action, "Abrir Victorique")
	set(status, "Instalação concluída. Use o menu Iniciar para abrir ou configurar novamente.")
	if _, err := os.Stat(local("tools", "codex", "codex.exe")); err == nil {
		call("ShowWindow", login, 5)
	}
}

func proc(h, m, w, l uintptr) uintptr {
	switch m {
	case 0x111:
		switch w {
		case 1:
			if busy {
				return 0
			}
			if !ready {
				begin()
				return 0
			}
			if err := command(local(".venv", "Scripts", "pythonw.exe"), "run.py").Start(); err != nil {
				alert(err.Error())
				return 0
			}
			call("DestroyWindow", h)
		case 2:
			if ready {
				cmd := command(local("tools", "codex", "codex.exe"), "login")
				cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x10}
				if err := cmd.Start(); err != nil {
					alert(err.Error())
				}
			}
		}
	case 0x8001:
		var e update
		select {
		case e = <-events:
		default:
			return 0
		}
		if e.done {
			finish(e.err)
		} else {
			set(status, e.message)
		}
	case 0x10:
		if busy {
			alert("Aguarde a etapa em andamento para fechar o instalador.")
		} else {
			call("DestroyWindow", h)
		}
	case 2:
		call("PostQuitMessage", 0)
	default:
		return call("DefWindowProcW", h, m, w, l)
	}
	return 0
}
func main() {
	runtime.LockOSThread()
	if len(os.Args) == 2 && (os.Args[1] == "--self-test" || os.Args[1] == "--smoke") {
		var err error
		root, err = os.MkdirTemp("", "Victorique teste ")
		if err != nil {
			os.Exit(1)
		}
		if os.Args[1] == "--smoke" {
			err = install([]string{"--smoke"}, func(s string) { fmt.Println(s) })
		} else {
			err = unpack(payload, false)
		}
		for _, f := range []string{"run.py", "app/ui/index.html", "scripts/windows_setup.py", "requirements-windows.txt"} {
			if _, e := os.Stat(local(f)); e != nil && err == nil {
				err = e
			}
		}
		if err != nil {
			fmt.Fprintln(os.Stderr, err, root)
			os.Exit(1)
		}
		os.RemoveAll(root)
		return
	}
	base := os.Getenv("LOCALAPPDATA")
	if !filepath.IsAbs(base) {
		alert("LOCALAPPDATA indisponível.")
		return
	}
	root = filepath.Join(base, "Victorique")
	mutex, _, err := kernel.NewProc("CreateMutexW").Call(0, 0, uintptr(unsafe.Pointer(ptr("Local\\VictoriqueInstaller"))))
	if mutex == 0 || err == syscall.Errno(183) {
		alert("Já existe um instalador aberto.")
		return
	}
	instance, _, _ = kernel.NewProc("GetModuleHandleW").Call(0)
	class := windowClass{proc: syscall.NewCallback(proc), instance: instance, cursor: call("LoadCursorW", 0, 32512), background: 16, name: ptr("VictoriqueSetup")}
	if call("RegisterClassW", uintptr(unsafe.Pointer(&class))) == 0 {
		alert("Falha ao registrar a janela.")
		return
	}
	window = call("CreateWindowExW", 0, uintptr(unsafe.Pointer(class.name)), uintptr(unsafe.Pointer(ptr("Victorique   •   Instalação e componentes"))),
		0x00ca0000, 0x80000000, 0x80000000, 566, 608, 0, 0, instance, 0)
	if window == 0 {
		alert("Falha ao abrir o instalador.")
		return
	}
	font, _, _ = syscall.NewLazyDLL("gdi32.dll").NewProc("CreateFontW").Call(17, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, uintptr(unsafe.Pointer(ptr("Segoe UI"))))
	widget("STATIC", "Victorique    /    Windows x64", 0, 24, 16, 510, 22, 0)
	widget("STATIC", "Inclui Python 3.13, ambiente virtual, interface e WebView2.\r\nEscolha os extras. Feche a Victorique antes de atualizar.", 0, 24, 45, 510, 46, 0)
	check("small", "Qwen 2.5 3B   ·   uso geral   ·   1,9 GB", 96, true)
	check("coder", "Qwen 2.5 Coder 7B   ·   programação   ·   4,7 GB", 126, false)
	check("large", "Qwen 3 8B   ·   conversas e análise   ·   5,2 GB", 156, false)
	check("codex", "Codex CLI   ·   requer uma conta e internet", 186, false)
	check("voice", "Voz e ditado offline em português   ·   Piper e Vosk", 216, true)
	check("ocr", "OCR com Tesseract via WinGet   ·   pode pedir elevação", 246, false)
	check("vision", "Qwen 3.5 4B   ·   visão com Ollama   ·   3,3 GB", 276, false)
	check("llama", "Qwen 3.5 9B + projetor   ·   llama.cpp CPU   ·   6,4 GB", 306, false)
	check("advanced", "Voz avançada   ·   OmniVoice e Faster Whisper", 336, false)
	widget("STATIC", "Os modelos Ollama incluem a busca nos documentos.\r\nDestino: %LOCALAPPDATA%\\Victorique", 0, 24, 374, 508, 50, 0)
	status = widget("STATIC", "É preciso ter internet. Reserve 35 GB ou mais para instalar todas as opções.", 0, 24, 434, 505, 58, 0)
	action = widget("BUTTON", "Instalar ou reparar", 0x10001, 346, 507, 178, 38, 1)
	login = widget("BUTTON", "Entrar no Codex", 0x10000, 24, 507, 180, 38, 2)
	call("ShowWindow", login, 0)
	call("ShowWindow", window, 5)
	message := new(msg)
	p := uintptr(unsafe.Pointer(message))
	for int32(call("GetMessageW", p, 0, 0, 0)) > 0 {
		if call("IsDialogMessageW", window, p) == 0 {
			call("TranslateMessage", p)
			call("DispatchMessageW", p)
		}
	}
	runtime.KeepAlive(message)
}
