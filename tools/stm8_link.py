"""ST-LINK/V2 WinUSB transport for the STM8S103F3 on this workstation.
Protocol follows vdudouyt/stm8flash stlinkv2.c. No option-byte or EEPROM writes.
"""
import ctypes as c
from ctypes import wintypes as w
import time
import uuid

class STM8Link:
    def __init__(self):
        self.cfg = c.WinDLL('cfgmgr32', use_last_error=True)
        self.kernel = c.WinDLL('kernel32', use_last_error=True)
        self.usb = c.WinDLL('winusb', use_last_error=True)
        P, U, B = c.c_void_p, w.ULONG, c.c_ubyte
        self.cfg.CM_Get_Device_Interface_List_SizeW.argtypes = [c.POINTER(U), P, w.LPCWSTR, U]
        self.cfg.CM_Get_Device_Interface_List_SizeW.restype = U
        self.cfg.CM_Get_Device_Interface_ListW.argtypes = [P, w.LPCWSTR, w.LPWSTR, U, U]
        self.cfg.CM_Get_Device_Interface_ListW.restype = U
        self.kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, P, w.DWORD, w.DWORD, P]
        self.kernel.CreateFileW.restype = w.HANDLE
        self.kernel.CloseHandle.argtypes = [w.HANDLE]
        self.kernel.CloseHandle.restype = w.BOOL
        self.usb.WinUsb_Initialize.argtypes = [w.HANDLE, c.POINTER(P)]
        self.usb.WinUsb_Initialize.restype = w.BOOL
        self.usb.WinUsb_Free.argtypes = [P]
        self.usb.WinUsb_Free.restype = w.BOOL
        self.usb.WinUsb_SetPipePolicy.argtypes = [P, B, U, U, P]
        self.usb.WinUsb_SetPipePolicy.restype = w.BOOL
        for name in ('WinUsb_WritePipe', 'WinUsb_ReadPipe'):
            fn = getattr(self.usb, name)
            fn.argtypes = [P, B, P, U, c.POINTER(U), P]
            fn.restype = w.BOOL
        guid = c.create_string_buffer(uuid.UUID('DBCE1CD9-A320-4B51-A365-A0C3F3C5FB29').bytes_le)
        device_id = 'USB\\VID_0483&PID_3748\\000000000001'
        size = U()
        rc = self.cfg.CM_Get_Device_Interface_List_SizeW(c.byref(size), guid, device_id, 0)
        if rc:
            raise RuntimeError(f'Interface size: {rc}')
        paths = c.create_unicode_buffer(size.value)
        rc = self.cfg.CM_Get_Device_Interface_ListW(guid, device_id, paths, size.value, 0)
        if rc or not paths.value:
            raise RuntimeError(f'No present ST-LINK WinUSB interface: {rc}')
        self.handle = self.kernel.CreateFileW(paths.value, 0xC0000000, 3, None, 3, 0x40000000, None)
        if self.handle == c.c_void_p(-1).value:
            raise OSError(c.get_last_error(), 'Open ST-LINK')
        self.interface = P()
        self.entered = False
        self.reset_asserted = False
        self.check(self.usb.WinUsb_Initialize(self.handle, c.byref(self.interface)), 'WinUSB initialize')
        timeout = U(3000)
        for endpoint in (0x02, 0x81):
            self.check(self.usb.WinUsb_SetPipePolicy(self.interface, endpoint, 3, c.sizeof(timeout), c.byref(timeout)), 'USB timeout')
        self.send(0xF1)
        raw = self.receive(6)
        packed = (raw[0] << 8) | raw[1]
        self.firmware = f'V{(packed >> 12) & 15}J{(packed >> 6) & 63}S{packed & 63}'

    @staticmethod
    def check(ok, label):
        if not ok:
            raise OSError(c.get_last_error(), label)

    def transmit(self, payload):
        data = (c.c_ubyte * len(payload)).from_buffer_copy(payload)
        size = w.ULONG()
        self.check(self.usb.WinUsb_WritePipe(self.interface, 2, data, len(payload), c.byref(size), None), 'USB transmit')
        if size.value != len(payload):
            raise RuntimeError('Short USB write')

    def send(self, *command, payload=b''):
        prefix = bytes(command)
        first = payload[:16 - len(prefix)]
        self.transmit((prefix + first).ljust(16, b'\x00'))
        if len(payload) > len(first):
            self.transmit(payload[len(first):])

    def receive(self, length):
        data = (c.c_ubyte * length)()
        size = w.ULONG()
        self.check(self.usb.WinUsb_ReadPipe(self.interface, 0x81, data, length, c.byref(size), None), 'USB receive')
        if size.value != length:
            raise RuntimeError(f'Short USB read: {size.value}/{length}')
        return bytes(data)

    def swim(self, subcommand, *args, payload=b''):
        self.send(0xF4, subcommand, *args, payload=payload)
        for _ in range(100):
            self.send(0xF4, 9)
            status = self.receive(4)
            if status[0] == 0:
                return
            if status[0] != 1:
                raise RuntimeError(f'SWIM 0x{subcommand:02X}: {status.hex(" ")}')
            time.sleep(0.005)
        raise TimeoutError(f'SWIM 0x{subcommand:02X}: busy')

    def enter(self, reset_target=True):
        self.send(0xF5)
        mode = self.receive(2)[0]
        if mode == 2:
            self.send(0xF2, 0x21)
        elif mode in (0, 1, 4):
            self.send(0xF3, 7)
            time.sleep(0.1)
        if mode != 3:
            self.send(0xF4, 0)
        self.entered = True
        self.send(0xF4, 0x0D)
        self.buffer_size = int.from_bytes(self.receive(2), 'little')
        self.send(0xF4, 2, 1)
        self.receive(8)
        if reset_target:
            self.reset_asserted = True
            self.swim(7)
        self.swim(4)
        # Volatile SWIM_CSR only: debug access with interrupts masked.
        self.write_reg(0x7F80, 0xA1)
        if reset_target:
            self.swim(8)
            self.reset_asserted = False
        time.sleep(0.001)

    def read(self, address, length):
        output = bytearray()
        while length:
            n = min(length, self.buffer_size, 1024)
            self.swim(0x0B, n >> 8, n & 255, 0, (address >> 16) & 255, (address >> 8) & 255, address & 255)
            self.send(0xF4, 0x0C)
            output.extend(self.receive(n))
            address += n
            length -= n
        return bytes(output)

    def write_reg(self, address, value):
        allowed = {0x7F80, 0x7F99, 0x50C6, 0x5062, 0x505F, 0x505B, 0x505C}
        if address not in allowed:
            raise ValueError(f'Register write forbidden: 0x{address:04X}')
        self.swim(0x0A, 0, 1, 0, 0, address >> 8, address & 255, value & 255)

    def program_block(self, address, data):
        if address % 64 or len(data) != 64 or not 0x8000 <= address <= 0x9FC0:
            raise ValueError('Only aligned 64-byte application-flash blocks are permitted')
        self.swim(0x0A, 0, 64, 0, 0, address >> 8, address & 255, payload=data)

    def reset(self):
        self.write_reg(0x7F80, self.read(0x7F80, 1)[0] | 4)
        self.swim(5)
        time.sleep(0.005)

    def close(self):
        try:
            if self.reset_asserted:
                self.swim(8)
            if self.entered:
                self.send(0xF4, 1)
        finally:
            self.usb.WinUsb_Free(self.interface)
            self.kernel.CloseHandle(self.handle)
