import mmap
import os
import struct
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache

PT_LOAD = 1
PT_NOTE = 4
SHT_SYMTAB = 2
SHT_DYNSYM = 11
STT_FUNC = 2
NT_PRSTATUS = 1
NT_FILE = 0x46494C45
EM_X86_64 = 62
EM_AARCH64 = 183
REGISTERS_OFFSET = 112
MAX_FRAMES = 32
SCAN_BYTES = 65536
GUARD_REACH = 16 * 1024 * 1024
ANONYMOUS = "[anon]"


@dataclass(frozen=True)
class CoreReport:
    frames: tuple
    stack_used: int | None


def program_headers(image):
    offset = struct.unpack_from("<Q", image, 32)[0]
    size, count = struct.unpack_from("<HH", image, 54)
    for index in range(count):
        kind, _, position, address, _, stored, length, _ = struct.unpack_from(
            "<IIQQQQQQ", image, offset + index * size)
        yield kind, position, address, stored, length


class Module:
    def __init__(self, path):
        self.name = os.path.basename(path)
        self.loads = []
        symbols = {}
        with open(path, "rb") as handle:
            self.image = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        if self.image[:4] == b"\x7fELF":
            self.loads = [(position, address, stored)
                          for kind, position, address, stored, _ in program_headers(self.image)
                          if kind == PT_LOAD]
            self.read_symbols(symbols)
        self.starts = sorted(symbols)
        self.symbols = symbols

    def read_symbols(self, symbols):
        offset = struct.unpack_from("<Q", self.image, 40)[0]
        size, count = struct.unpack_from("<HH", self.image, 58)
        sections = [struct.unpack_from("<IIQQQQIIQQ", self.image, offset + i * size)
                    for i in range(count)]
        for section in sections:
            if section[1] not in (SHT_SYMTAB, SHT_DYNSYM):
                continue
            strings = sections[section[6]][4]
            for entry in range(section[4], section[4] + section[5], 24):
                name, info, _, _, value, length = struct.unpack_from(
                    "<IBBHQQ", self.image, entry)
                if info & 0xF == STT_FUNC and value and name:
                    end = self.image.find(b"\0", strings + name)
                    label = self.image[strings + name:end].decode("utf-8", "replace")
                    symbols.setdefault(value, (length, label.split("@")[0]))

    def address_of(self, file_offset):
        for position, address, stored in self.loads:
            if position <= file_offset < position + stored:
                return address + file_offset - position
        return file_offset

    def label(self, file_offset):
        address = self.address_of(file_offset)
        index = bisect_right(self.starts, address) - 1
        if index >= 0:
            start = self.starts[index]
            length, name = self.symbols[start]
            if address < start + max(length, 4):
                return name
        return f"{self.name}+{address:#x}"


@lru_cache(maxsize=64)
def load_module(path):
    try:
        return Module(path)
    except (OSError, ValueError, struct.error, IndexError):
        return None


class Core:
    def __init__(self, image):
        if image[:4] != b"\x7fELF":
            raise ValueError("not a core file")
        self.image = image
        self.machine = struct.unpack_from("<H", image, 18)[0]
        self.segments = []
        self.mappings = []
        self.registers = None
        for kind, position, address, stored, length in program_headers(image):
            if kind == PT_LOAD:
                self.segments.append((address, length, position, stored))
            elif kind == PT_NOTE:
                self.read_notes(position, stored)

    def read_notes(self, position, stored):
        end = position + stored
        while position + 12 <= end:
            name_size, size, kind = struct.unpack_from("<III", self.image, position)
            body = position + 12 + (name_size + 3 & ~3)
            if kind == NT_PRSTATUS and self.registers is None:
                self.registers = body + REGISTERS_OFFSET
            elif kind == NT_FILE:
                self.read_mappings(body)
            position = body + (size + 3 & ~3)

    def read_mappings(self, body):
        count, page = struct.unpack_from("<QQ", self.image, body)
        entries = [struct.unpack_from("<QQQ", self.image, body + 16 + i * 24)
                   for i in range(count)]
        names = self.image[body + 16 + count * 24:]
        position = 0
        for start, end, pages in entries:
            stop = names.find(b"\0", position)
            self.mappings.append((start, end, pages * page,
                                  names[position:stop].decode("utf-8", "replace")))
            position = stop + 1

    def register(self, index):
        return struct.unpack_from("<Q", self.image, self.registers + index * 8)[0]

    def state(self):
        if self.machine == EM_AARCH64:
            return self.register(32), self.register(31), self.register(29), self.register(30)
        if self.machine == EM_X86_64:
            return self.register(16), self.register(19), self.register(4), None
        return None

    def word(self, address):
        for start, _, position, stored in self.segments:
            if start <= address and address + 8 <= start + stored:
                if position + address - start + 8 > len(self.image):
                    return None
                return struct.unpack_from("<Q", self.image, position + address - start)[0]
        return None

    def mapping(self, address):
        for start, end, offset, path in self.mappings:
            if start <= address < end:
                return load_module(path), offset + address - start
        return None, None

    def label(self, address):
        module, offset = self.mapping(address)
        return module.label(offset) if module else ANONYMOUS

    def follows_call(self, address):
        module, offset = self.mapping(address - 4)
        if module is None or offset + 4 > len(module.image):
            return False
        instruction = struct.unpack_from("<I", module.image, offset)[0]
        return instruction & 0xFC000000 == 0x94000000 or instruction & 0xFFFFFC1F == 0xD63F0000

    def stack_used(self, pointer):
        above = [(start, start + length) for start, length, _, _ in self.segments
                 if start + length > pointer and start <= pointer + GUARD_REACH]
        if not above:
            return None
        return min(above)[1] - pointer

    def chain(self, frame):
        addresses = []
        while frame and len(addresses) < MAX_FRAMES:
            following, returning = self.word(frame), self.word(frame + 8)
            if following is None or not returning:
                break
            addresses.append(returning)
            if following <= frame:
                break
            frame = following
        return addresses

    def scan(self, pointer):
        addresses = []
        for slot in range(pointer, pointer + SCAN_BYTES, 8):
            value = self.word(slot)
            if value is not None and self.follows_call(value):
                addresses.append(value)
                if len(addresses) == MAX_FRAMES:
                    break
        return addresses

    def report(self):
        state = self.state() if self.registers is not None else None
        if state is None:
            return CoreReport((), None)
        counter, pointer, frame, link = state
        chain = self.chain(frame)
        if len(chain) < 3 and self.machine == EM_AARCH64:
            chain = self.scan(pointer)
        addresses = [counter]
        if link and self.follows_call(link) and self.label(link) != self.label(counter) \
                and (not chain or chain[0] != link):
            addresses.append(link)
        frames = []
        for address in addresses + chain:
            label = self.label(address)
            if not frames or frames[-1] != label:
                frames.append(label)
        return CoreReport(tuple(frames[:MAX_FRAMES]), self.stack_used(pointer))


def analyse(path):
    try:
        with open(path, "rb") as handle, \
                mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as image:
            return Core(image).report()
    except (OSError, ValueError, struct.error, IndexError):
        return None
