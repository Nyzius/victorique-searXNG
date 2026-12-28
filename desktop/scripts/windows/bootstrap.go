// Victorique Windows bootstrap. Only the Go standard library is required.
package main

import (
	"archive/zip"
	"bufio"
	"bytes"
	"crypto/sha256"
	_ "embed"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

//go:embed app.zip
var payload []byte

const uvURL = "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-x86_64-pc-windows-msvc.zip"
const uvHash = "acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c"

var root string

func local(parts ...string) string { return filepath.Join(root, filepath.Join(parts...)) }

func unpack(data []byte, uvOnly bool) error {
	archive, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return err
	}
	for _, entry := range archive.File {
		if entry.FileInfo().IsDir() {
			continue
		}
		name := filepath.FromSlash(entry.Name)
		if !filepath.IsLocal(name) {
			return fmt.Errorf("caminho inválido: %s", name)
		}
		if uvOnly {
			if filepath.Base(name) != "uv.exe" {
				continue
			}
			name = "uv.exe"
		}
		dest := local(name)
		if err = os.MkdirAll(filepath.Dir(dest), 0755); err != nil {
			return err
		}
		src, err := entry.Open()
		if err != nil {
			return err
		}
		tmp, err := os.CreateTemp(filepath.Dir(dest), "setup-*")
		if err != nil {
			src.Close()
			return err
		}
		_, err = io.Copy(tmp, src)
		closeErr := tmp.Close()
		src.Close()
		if err == nil {
			err = closeErr
		}
		if err == nil {
			err = os.Rename(tmp.Name(), dest)
		}
		if err != nil {
			os.Remove(tmp.Name())
			return err
		}
		if uvOnly {
			return nil
		}
	}
	if uvOnly {
		return fmt.Errorf("uv.exe ausente")
	}
	return nil
}

func fetchUV() error {
	cache := local("uv-0.13.15.zip")
	blob, _ := os.ReadFile(cache)
	if fmt.Sprintf("%x", sha256.Sum256(blob)) != uvHash {
		client := http.Client{Timeout: 10 * time.Minute}
		response, err := client.Get(uvURL)
		if err != nil {
			return err
		}
		defer response.Body.Close()
		if response.StatusCode != 200 {
			return fmt.Errorf("uv: %s", response.Status)
		}
		blob, err = io.ReadAll(io.LimitReader(response.Body, 32<<20))
		if err != nil {
			return err
		}
		if fmt.Sprintf("%x", sha256.Sum256(blob)) != uvHash {
			return fmt.Errorf("SHA-256 incorreto para uv")
		}
		if err = os.WriteFile(cache, blob, 0600); err != nil {
			return err
		}
	}
	return unpack(blob, true)
}

func command(program string, args ...string) *exec.Cmd {
	cmd := exec.Command(program, args...)
	cmd.Dir = root
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	return cmd
}

func install(options []string, progress func(string)) error {
	if err := os.MkdirAll(root, 0755); err != nil {
		return err
	}
	log, err := os.Create(local("setup.log"))
	if err != nil {
		return err
	}
	defer log.Close()
	step := func(s string) { fmt.Fprintln(log, s); progress(s) }
	if _, err := os.Stat(local("run.py")); err == nil {
		client := http.Client{Timeout: 1500 * time.Millisecond}
		if r, err := client.Get("http://127.0.0.1:8765/api/ping"); err == nil {
			r.Body.Close()
			if r.StatusCode == 200 {
				return fmt.Errorf("encerre a Victorique, inclusive na bandeja, antes de atualizar")
			}
		}
	}
	step("Preparando os arquivos da Victorique…")
	if err = unpack(payload, false); err != nil {
		return err
	}
	step("Baixando e verificando o gerenciador de Python (uv)…")
	if err = fetchUV(); err != nil {
		return err
	}
	for key, dir := range map[string]string{"UV_PYTHON_INSTALL_DIR": "runtime", "UV_PYTHON_BIN_DIR": "bin", "UV_CACHE_DIR": "cache"} {
		os.Setenv(key, local(dir))
	}
	os.Setenv("PYTHONUTF8", "1")
	os.Setenv("UV_PYTHON_DOWNLOADS", "automatic")
	os.Unsetenv("PYTHONHOME")
	os.Unsetenv("PYTHONPATH")
	os.Unsetenv("VIRTUAL_ENV")
	step("Instalando Python 3.13 privado e preparando o ambiente virtual…")
	cmd := command(local("uv.exe"), "--no-config", "venv", "--seed", "--no-project", "--allow-existing", "--managed-python", "--python", "3.13", local(".venv"))
	cmd.Stdout = log
	cmd.Stderr = log
	if err = cmd.Run(); err != nil {
		return fmt.Errorf("Python: %w", err)
	}
	step("Instalando bibliotecas da Victorique…")
	python := local(".venv", "Scripts", "python.exe")
	cmd = command(local("uv.exe"), "--no-config", "pip", "install", "--python", python, "-r", "requirements-windows.txt")
	cmd.Stdout = log
	cmd.Stderr = log
	if err = cmd.Run(); err != nil {
		return fmt.Errorf("bibliotecas: %w", err)
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	installed := local("Victorique-Setup.exe")
	if !strings.EqualFold(exe, installed) {
		data, err := os.ReadFile(exe)
		if err != nil {
			return err
		}
		if err = os.WriteFile(installed, data, 0700); err != nil {
			return err
		}
	}
	cmd = command(python, append([]string{"-u", "scripts/windows_setup.py"}, options...)...)
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	cmd.Stderr = log
	if err = cmd.Start(); err != nil {
		return err
	}
	lines := bufio.NewScanner(pipe)
	for lines.Scan() {
		step(lines.Text())
	}
	if err = cmd.Wait(); err != nil {
		return fmt.Errorf("componentes: %w", err)
	}
	return lines.Err()
}
