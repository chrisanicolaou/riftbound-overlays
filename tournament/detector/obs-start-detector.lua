-- Starts the Riftbound card detector in the background whenever OBS opens.
--
-- Add it once: in OBS, Tools > Scripts > "+" and pick this file. From then on OBS starts the detector each time it
-- opens (and once straight away, when you add it). The detector watches the overhead camera only while OBS records
-- or streams the tournament scene, and stops by itself about a minute after OBS closes. It has no window: what it
-- does goes to tournament/detector/logs/, and the control panel's "Card detector" line shows its status.
--
-- Only one detector runs at a time, so reloading this script, or also starting start-detector.bat, is harmless.

local obs = obslua
local ffi = require("ffi")

-- (pcall: declaring them again, when OBS reloads the script, is an error)
pcall(ffi.cdef, [[
  int MultiByteToWideChar(unsigned int codePage, unsigned long flags, const char* str, int len, wchar_t* out, int outLen);
  void* ShellExecuteW(void* hwnd, const wchar_t* op, const wchar_t* file, const wchar_t* params, const wchar_t* dir, int show);
]])

local function log(level, msg)
  if obs.script_log then obs.script_log(level, msg) else print(msg) end
end

-- Windows wants UTF-16 text; OBS gives this script UTF-8 (paths with accents included).
local function wide(s)
  local n = ffi.C.MultiByteToWideChar(65001, 0, s, -1, nil, 0)
  local buf = ffi.new("wchar_t[?]", n)
  ffi.C.MultiByteToWideChar(65001, 0, s, -1, buf, n)
  return buf
end

local function windows_path(p)
  return (p:gsub("/", "\\"))
end

function script_description()
  return "Starts the Riftbound card detector in the background whenever OBS opens. It watches the overhead camera " ..
         "while OBS records or streams the tournament scene, and stops by itself after OBS closes. " ..
         "Its log is in tournament/detector/logs."
end

function script_load(settings)
  local dir = windows_path(script_path())  -- this file's folder, ending in a slash
  local exe = dir .. ".venv\\Scripts\\pythonw.exe"
  local f = io.open(exe, "rb")
  if f == nil then
    log(obs.LOG_WARNING, "Card detector not started: " .. exe .. " is missing. Run setup.bat in " .. dir .. " first.")
    return
  end
  f:close()
  local ok, result = pcall(function()
    local shell32 = ffi.load("shell32")
    -- SW_HIDE (0): no window. The working folder must be the detector's, for "-m rbdetect".
    return tonumber(ffi.cast("intptr_t", shell32.ShellExecuteW(nil, wide("open"), wide(exe),
      wide("-m rbdetect run --with-obs"), wide(dir), 0)))
  end)
  if not ok then
    log(obs.LOG_WARNING, "Card detector not started: " .. tostring(result))
  elseif result <= 32 then
    log(obs.LOG_WARNING, "Card detector not started: Windows error " .. tostring(result) .. ".")
  else
    log(obs.LOG_INFO, "Card detector started (" .. exe .. "). Its log is in " .. dir .. "logs\\")
  end
end
