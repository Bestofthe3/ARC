import multiprocessing as mp
import numpy as np
import math as m
import time
import pygame
import mmap
from pathlib import Path

DRAW_FREQUENCY = 24
CLOCK_PERIOD = 1 / 10_000
INSTRUCTION_PERIOD = 10 * CLOCK_PERIOD
"""Every instruction's length must be a multiple of this period."""
RESOLUTION = (128, 128)
SCREEN_W, SCREEN_H = RESOLUTION
SECTION_SIZES = [
    # These are measured in 16-bit words
    8192, # Program memory
    40448, # Free memory
    16384, # Video memory
    512, # Memory dedicated to the Stack
    # This is measured in 64-bit blocks
    65536
]
MEM_SECTION_STARTS = [
    0x0, # Program memory
    0x2000, # Free memory
    0xBE00, # Video memory
    0xFE00 # Memory dedicated to the Stack
]
# Floating-point positive and negative infinity
INF_DIGS = int("111111111111111", 2)
"""The last 15 digits of the ARC's floating-point infinity."""
POS_INF = int("0111111111111111", 2)
NEG_INF = int("1111111111111111", 2)

def bytes_to_word_ints(inp: bytes) -> np.ndarray:
    bin_digs = [f"{b:08b}" for b in inp]
    word_digs = []
    for i in range(0, len(bin_digs), 2): # <- THIS SEEMS TO WORK NOW
        word_digs.append(int(bin_digs[i] + bin_digs[i+1], 2))
    return word_digs

def find_section_in_mem(inp: int) -> int:
    '''Given a word address `inp` in memory, returns what section
    of memory that word will be found in.'''
    if not isinstance(inp, int) or inp < 0 or inp > 0xFFFF:
        raise ValueError(f"input to find_section_in_mem() must be an int between 0 and 0xFFFF: got {inp}")
    elif inp < 0x2000:
        return 0 # Program Memory
    elif inp < 0xBE00:
        return 1 # Free Memory
    elif inp < 0xFE00:
        return 2 # Video Memory
    elif inp <= 0xFFFF:
        return 3 # Stack Memory

def get_data(section: int, file_lock) -> np.ndarray:
    '''Returns a section of data from one of the data files as an
    array of 16-bit integers. Sections 0 - 3 are in Memory, while
    section 4 is in Disc.
    
    If `section = 0`: return the data in memory from word address 0x0000
    to 0x1FFF (AKA byte `0` to `16383`) inclusive. This is the Program
    Memory, or where all the instructions are stored.

    If `section = 1`: return data in memory from word address `0x2000`
    to
    `0xBDFF` (AKA byte `16384` to `113663`) inclusive. This is the
    Video Memory, or VRAM, where the pixel data is stored.

    If `section = 2`: return data in memory from word address `0xDE00`
    to `0xFDFF` (AKA byte `113664` to `130047`) inclusive. This is the
    Video Memory, or VRAM, where the pixel data is stored.
    
    If `section = 3`: return data in memory from word address `0xFE00`
    to `0xFFFF` (AKA byte `130048` to `131070`) inclusive. This is where
    the Program Stack is stored, which starts at address `0xFFFF` and
    grows downwards.

    If `section = 4`: return all 512 Kb of data stored in `disc.bin`.
    '''

    path =  "Data\\memory.bin" if section != 4 else "Data\\disc.bin"
    with file_lock:
        with open(path, 'rb') as f:
            with mmap.mmap(
                f.fileno(),
                length=0,
                access=mmap.ACCESS_READ
            ) as mm:
                # converts the word addresses to bytes for mapping to a list
                match section:
                    case 0:
                        data = mm[0 : (0x1FFF + 1) * 2]
                    case 1:
                        data = mm[0x2000 * 2 : (0xBDFF + 1) * 2]
                    case 2:
                        data = mm[0xBE00 * 2 : (0xFDFF + 1) * 2]
                    case 3:
                        data = mm[0xFE00  * 2: (0xFFFF + 1) * 2]
                    case 4:
                        data = mm[:]
    if section != 4:
        return np.frombuffer(data, dtype=">u2").astype(np.uint16)
    else:
        return np.frombuffer(data, dtype=">u8").astype(np.uint64)

def write_data(section: int, data: np.ndarray, file_lock) -> None:
    """`section` follows the same pattern as that in `get_data`.
    
    0 -> Program Memory
    
    1 -> Free Memory
    
    2 -> Video Memory
    
    3 -> Stack Memory

    4 -> Disc
    """

    if data.size != SECTION_SIZES[section]:
        if section != 4:
            raise ValueError((
                f"memory section {section} (memory) must contain "
                f"{SECTION_SIZES[section]} words, got {data.size}"
            ))
        else:
            raise ValueError((
                f"section 4 (disc) must contain 65536 blocks, "
                f"got {data.size}"
            ))
    
    
    with file_lock:
        if section != 4:
            section_bytes = np.asarray(data, dtype=">u2").tobytes()
            path = Path("Data\\memory.bin")
            with path.open("r+b") as memory_file:
                memory_file.seek(MEM_SECTION_STARTS[section] * 2)
                memory_file.write(section_bytes)
        else:
            section_bytes = np.asarray(data, dtype=">u8").tobytes()
            path = Path("Data\\disc.bin")
            with path.open("r+b") as memory_file:
                memory_file.write(section_bytes)

def binary(inp: int, length: int | None = None) -> str:
    '''Returns the binary string of `inp`, without the `0b` prefix.
    
    if `length` is an integer, the result will have either leading
    zeros placed to the left or will be truncated from left to right
    until its length is the same as `length`.'''
    
    if (not isinstance(length, int) or length < 0) and length is not None:
        raise ValueError(f"length must be a positive integer: got {length}")
    
    if length == 0:
        return ''
    elif length is not None:
        res = bin(inp)[2:]
        if len(res) < length:
            return ('0' * (length - len(res))) + res
        elif len(res) > length:
            return res[len(res) - length :]
        else:
            return res
    else:
        return bin(inp)[2:]

def run_draw_loop(period, stop, file_lock):
    '''A function that runs once, but has a loop inside
    that runs once every interval of length `period`. Renders the data
    in the VRAM section of the `memory.bin` file to a 128x128 Pygame
    window.'''
    next_run = time.monotonic()

    pygame.init()
    screen = pygame.display.set_mode((256, 256), pygame.SCALED)
    pygame.display.set_caption("ARC Screen Output")
    screen.fill((0, 0, 0))
    display_surface = pygame.Surface(RESOLUTION)
    pixel_buffer = np.zeros(RESOLUTION, dtype=int)
    clock = pygame.Clock()
    try:
        while not stop.is_set():
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    stop.set()
                    break

            if stop.is_set():
                break

            pixel_buffer = get_data(2, file_lock).reshape(
                (SCREEN_H, SCREEN_W)
            )

            # Pygame boilerplate
            r = ((pixel_buffer >> 10) & 0x1F) * 255 // 31 # Leftmost (largest) 8 bits
            g = ((pixel_buffer >> 5) & 0x1F) * 255 // 31
            b = (pixel_buffer & 0x1F) * 255 // 31 # Rightmost (smallest) 8 bits
            rgb_rows = np.stack([r, g, b], axis=-1).astype(np.uint8)
            rgb_buffer = np.flip(rgb_rows, axis=0).swapaxes(0, 1)
            pygame.surfarray.blit_array(display_surface, rgb_buffer)
            scaled_surface = pygame.transform.scale(
                display_surface,
                screen.get_size()
            )
            screen.blit(scaled_surface, (0, 0))
            pygame.display.flip()

            # Timing boilerplate
            next_run += period
            now = time.monotonic()
            if next_run <= now:
                missed = int((now - next_run) // period) + 1
                next_run += missed * period
            stop.wait(max(0, next_run - time.monotonic()))
            clock.tick()

            #print(clock.get_fps())
    finally:
        pygame.quit()

def run_interpreter_loop(stop, file_lock):
    '''A function that runs once per process, but has a loop inside
    that runs once every interval of length `period`.'''
    next_run = time.monotonic()

    # A list of the data from each of the sections
    sections = [
        program_data := get_data(0, file_lock),
        free_mem := get_data(1, file_lock),
        video_mem := get_data(2, file_lock),
        stack_mem := get_data(3, file_lock),
        disc := get_data(4, file_lock)
    ]

    cpu_flags = {
        "zero": 0,
        "sign": 0,
        "carry_borrow": 0,
        "overflow": 0,
        "greater_than": 0,
        "div_by_zero": 0,
        "parity": 0,
        "always": 1
    }

    # The entire memory file in one variable
    mem = np.concatenate((program_data, free_mem, video_mem, stack_mem))

    FRAME_PERIOD = 1 / DRAW_FREQUENCY
    next_vram_write = next_run + FRAME_PERIOD

    # The registers are stored as variables for faster operations.
    # The values in these registers are always going to be unsigned
    # python integers.
    registers = [
        reg1 := 0,
        reg2 := 0,
        reg3 := 0,
        reg4 := 0
    ]

    def fetch_arguments(
            *arg_sizes: int
    ) -> tuple[int]:
        instruction_word = program_data[program_counter]
        # Creates a bit string of the entire instruction
        instruction_str = binary(instruction_word, length=16)
        # Grabs the arguments' bits
        res = []
        pointer = 4 # every instruction starts with a 4-bit opcode
        for size in arg_sizes:
            res.append(int(instruction_str[pointer : pointer + size], 2))
            pointer += size
        return res

    def update_sections(address, value, *, disc=False):
        """if `disc` is false, updates the specific section in
        `sections` to the value `value` according to the MEMORY address
        `address`. If `disc` is true, updates the disc section of `disc`
        within `sections`."""
        if not disc:
            if address < MEM_SECTION_STARTS[1]:
                sections[0][address - MEM_SECTION_STARTS[0]] = value
            elif address < MEM_SECTION_STARTS[2]:
                sections[1][address - MEM_SECTION_STARTS[1]] = value
            elif address < MEM_SECTION_STARTS[3]:
                sections[2][address - MEM_SECTION_STARTS[2]] = value
            else:
                sections[3][address - MEM_SECTION_STARTS[3]] = value
        else:
            sections[4][address] = value

    def split_float(inp: int) -> tuple[int, int, int]:
        s = inp >> 15
        e = (inp >> 10) & 0b11111
        m = inp & 0b1111111111
        return s, e, m

    # ----- INITIALIZATION -----
    mem[0xBDF0] = 0 # Program Counter
    update_sections(0xBDF0, 0)
    mem[0xBDF1] = 0xFFFF # Stack Pointer
    update_sections(0xBDF1, 0xFFFF)
    stack_pointer = mem[0xBDF1]
    program_counter = mem[0xBDF0]

    # ---- MAIN PROGRAM LOOP ----
    while not stop.is_set():
        now = time.monotonic()
        if now >= next_run:
            instruction = program_data[program_counter]
            opcode = instruction >> 12
            flags = None

            # Running the instructions
            match opcode:
                case 0: # NOP
                    pass

                case 1: # READ
                    # Grabs the two arguments' bits
                    reg_with_mem_addr, reg = fetch_arguments(2, 2)

                    # Doing the actual instruction work
                    mem_addr = registers[reg_with_mem_addr]
                    registers[reg] = int(mem[mem_addr])

                case 2: # WRITE
                    # Fetching the two arguments' bits
                    reg, reg_with_mem_addr = fetch_arguments(2, 2)

                    # Doing the actual instruction work
                    mem_addr = registers[reg_with_mem_addr]
                    mem[mem_addr] = np.uint16(registers[reg])
                    update_sections(mem_addr, np.uint16(registers[reg]))

                case 3: # IARITH
                    reg_in_1, reg_in_2, reg_out, op, alt = fetch_arguments(
                        2, 2, 2, 2, 1
                    )
                    match (op, alt):
                        case (0, _ as alt): # Add
                            res = registers[reg_in_1] + registers[reg_in_2]
                            if alt:
                                res += cpu_flags["carry_borrow"]

                            # Binary stuff for flag-setting later
                            bin_in_1 = binary(registers[reg_in_1], 16)
                            bin_in_2 = binary(registers[reg_in_2], 16)
                            bin_res = binary(res, 16)

                            # The actual instruction work
                            registers[reg_out] = res & 0xFFFF

                            # Setting the flags
                            flags = [int(x) for x in [
                                res & 0xFFFF == 0, # ZERO
                                int(bin_res[0]), # SIGN
                                res != res & 0xFFFF, # CARRYBORROW
                                ((bin_in_1[0] != bin_res[0]) # checks sign bits
                                 and (bin_in_2[0] != bin_res[0])), # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                bin(res).count("1") % 2 == 0 # PARITY
                                # ALWAYS is not included because it will be added
                                # automatically later.
                            ]]

                        case (1, _ as alt): # Sub
                            in1 = registers[reg_in_1]
                            in2 = registers[reg_in_2]
                            res = in1 - in2
                            if alt:
                                res -= cpu_flags["carry_borrow"]
                            
                            # Wrapping the result to 16 bits
                            out = res & 0xFFFF

                            registers[reg_out] = out

                            # Sign stuff for flag-setting
                            sign_1 = in1 >> 15
                            sign_2 = in2 >> 15
                            sign_res = out >> 15
                            overflow = (
                                (sign_1 != sign_2)
                                and (sign_1 != sign_res)
                            )

                            # Setting the flags
                            flags = [int(x) for x in [
                                out == 0, # ZERO
                                sign_res, # SIGN
                                res < 0, # CARRYBORROW
                                overflow, # OVERFLOW
                                # A > B when A - B > 0.
                                (sign_res == overflow) and not out == 0, # GREATERTHAN
                                0, # DIVBYZERO
                                bin(out).count("1") % 2 == 0 # PARITY
                            ]]
                            
                        case (2, _ as alt): # Mul
                            # Converting unsigned to signed equivalent.
                            # Same bit string, different value to Python.
                            s1 = (registers[reg_in_1] ^ 0x8000) - 0x8000
                            s2 = (registers[reg_in_2] ^ 0x8000) - 0x8000
                            # Converting signed int back into a 
                            # positive python integer with the proper
                            # binary representation
                            res = binary((s1 * s2) & 0xFFFFFFFF, 32)

                            res_l, res_r = res[:16], res[16:]

                            if alt:
                                registers[reg_out] = int(res_l, 2)
                            else:
                                registers[reg_out] = int(res_r, 2)

                            flags = [int(x) for x in [
                                int(res, 2) == 0, # ZERO
                                res_l[0], # SIGN
                                0, # CARRYBORROW
                                int(res_r[0] * 16 != res_l), # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                bin(res_l if alt else res_r).count("1") % 2 == 0 # PARITY
                            ]]

                        case (3, _ as alt): # Div
                            numer = (registers[reg_in_1] ^ 0x8000) - 0x8000
                            denom = (registers[reg_in_2] ^ 0x8000) - 0x8000
                            # * dividend = (quotient * divisor) + remainder
                            # AKA numer = (res_q * denom) + res_r
                            try:
                                # Rounds down towards -infinity
                                res_q, res_r = divmod(numer, denom)
                                div_by_zero = False
                            except ZeroDivisionError:
                                res_q = 0xFFFF # Arbitrary value
                                res_r = numer
                                div_by_zero = True

                            # Converting from signed python int to
                            # respective positive integer with the same
                            # 16-bit two's complement binary representation
                            res_q &= 0xFFFF
                            res_r &= 0xFFFF

                            if alt:
                                registers[reg_out] = res_r
                            else:
                                registers[reg_out] = res_q
                            
                            # ! Not quite so sure these work perfectly.
                            flags = [int(x) for x in [
                                res_q == 0 and res_r == 0, # ZERO
                                (res_q >> 15) & 1, # SIGN
                                0, # CARRYBORROW
                                numer == -0x8000 and denom == -1, # OVERFLOW
                                0, # GREATERTHAN
                                div_by_zero, # DIVBYZERO
                                bin(res_r if alt else res_q).count("1") % 2 == 0 # PARITY
                            ]]

                case 4: # FARITH
                    reg_in_1, reg_in_2, reg_out, op = fetch_arguments(
                        2, 2, 2, 2
                    )

                    in1 = registers[reg_in_1]
                    in2 = registers[reg_in_2]

                    in1_b = binary(in1)
                    in2_b = binary(in2)
                    
                    s1, e1, m1 = split_float(in1)
                    s2, e2, m2 = split_float(in2)

                    # * Remember all of the parts (s1, e1, m1, etc.)
                    # * are unsigned integers to Python.

                    # Adding the implied 1 to the end of the mantissa
                    m1 |= 1 << 10
                    m2 |= 1 << 10
                    
                    # TODO: This still needs to be fully tested
                    def add_floats():
                        nonlocal flags

                        # * Infinity special case
                        if is_float_inf(in1) or is_float_inf(in2):
                            if is_float_inf(in1) and not is_float_inf(in2):
                                res = (
                                    (s1 << 15) + INF_DIGS
                                )
                            elif is_float_inf(in2) and not is_float_inf(in1):
                                res = (
                                    (s2 << 15) + INF_DIGS
                                )
                            elif is_float_inf(in1) and is_float_inf(in2):
                                if s1 != s2:
                                    res = 0
                                elif s1 == 0:
                                    res = POS_INF
                                elif s1 == 1:
                                    res = NEG_INF
                            
                            registers[reg_out] = res
                            flags = [int(x) for x in [
                                res == 0, # ZERO
                                res >> 15 & 1, # SIGN
                                0, # CARRYBORROW
                                0, # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                bin(res).count("1") % 2 == 0 # PARITY
                            ]]

                        else:
                            # Aligning the exponents
                            exp_diff = e1 - e2
                            match np.sign(exp_diff):
                                # * This part causes the most precision loss
                                # * and could be changed later.
                                case -1: # e1 < e2
                                    e1 += abs(exp_diff)
                                    m1 >>= abs(exp_diff)
                                case 1: # e1 > e2
                                    e2 += abs(exp_diff)
                                    m2 >>= abs(exp_diff)

                            # Adding or subbing based on signs
                            if s1 == s2:
                                res_s = s1
                                res_e = e1
                                res_m = m1 + m2

                                # Overflow
                                if e1 == 0b11111 and res_m.bit_length() > 11:
                                    res_m = 0b11111111111
                                    res = (
                                        (res_s << 15)
                                        | (res_e << 10)
                                        # Removing that lead 1
                                        | res_m & 0x3ff
                                    )
                                    registers[reg_out] = res
                                    flags = [int(x) for x in [
                                        0, # ZERO
                                        res_s, # SIGN
                                        0, # CARRYBORROW
                                        1, # OVERFLOW
                                        0, # GREATERTHAN
                                        0, # DIVBYZERO
                                        bin(res).count("1") % 2 == 0 # PARITY
                                    ]]
                                else:
                                    # Re-aligning if the mantissa of the
                                    # result was too large
                                    if res_m.bit_length() > 11:
                                        res_e += 1
                                        res_m >>= 1
                                    res = (
                                        (res_s << 15)
                                        | (res_e << 10)
                                        | res_m & 0x3ff
                                    )
                                    registers[reg_out] = res
                                    flags = [int(x) for x in [
                                        res == 0, # ZERO
                                        res >> 15 & 1, # SIGN
                                        0, # CARRYBORROW
                                        0, # OVERFLOW
                                        0, # GREATERTHAN
                                        0, # DIVBYZERO
                                        bin(res).count("1") % 2 == 0 # PARITY
                                    ]]
                            else:
                                if m1 > m2:
                                    res_s = s1
                                    res_m = m1 - m2
                                    res_e = e1
                                    # With the implied 1, every
                                    # mantissa is a total of 11 bits
                                    # long
                                    m_diff = 11 - res_m.bit_length()
                                    if m_diff > 0:
                                        res_e -= m_diff
                                        res_m <<= m_diff
                                    
                                    res = (
                                        (res_s << 15)
                                        | (res_e << 10)
                                        # Removing that lead 1
                                        | res_m & 0x3ff
                                    )
                                    registers[reg_out] = res
                                    flags = [int(x) for x in [
                                        res == 0, # ZERO
                                        res >> 15 & 1, # SIGN
                                        0, # CARRYBORROW
                                        0, # OVERFLOW
                                        0, # GREATERTHAN
                                        0, # DIVBYZERO
                                        bin(res).count("1") % 2 == 0 # PARITY
                                    ]]

                                elif m1 == m2:
                                    registers[reg_out] = 0
                                    flags = [int(x) for x in [
                                        1, # ZERO
                                        0, # SIGN
                                        0, # CARRYBORROW
                                        0, # OVERFLOW
                                        0, # GREATERTHAN
                                        0, # DIVBYZERO
                                        1 # PARITY
                                    ]]

                                elif m1 < m2:
                                    res_s = s2
                                    res_m = m2 - m1
                                    res_e = e2
                                    m_diff = 11 - res_m.bit_length()
                                    if m_diff > 0:
                                        res_e -= m_diff
                                        res_m <<= m_diff
                                    
                                    res = (
                                        res_s << 15
                                        + res_e << 10
                                        + res_m
                                    )
                                    registers[reg_out] = res
                                    flags = [int(x) for x in [
                                        res == 0, # ZERO
                                        res >> 15 & 1, # SIGN
                                        0, # CARRYBORROW
                                        0, # OVERFLOW
                                        0, # GREATERTHAN
                                        0, # DIVBYZERO
                                        bin(res).count("1") % 2 == 0 # PARITY
                                    ]]

                    def mul_floats():
                        nonlocal flags
                        res_s  = s1 ^ s2

                        if any([is_float_zero(x) for x in (in1, in2)]):
                            registers[reg_out] = res_s << 15
                            flags = [int(x) for x in [
                                1, # ZERO
                                res_s, # SIGN
                                0, # CARRYBORROW
                                0, # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                not res_s # PARITY
                            ]]
                        elif any([is_float_inf(x) for x in (in1, in2)]):
                            registers[reg_out] = (res_s << 15) + INF_DIGS
                            flags = [int(x) for x in [
                                0, # ZERO
                                res_s, # SIGN
                                0, # CARRYBORROW
                                0, # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                res_s # PARITY
                            ]]
                        else:
                            # The decimal point has 20 bits after it,
                            # but res_m is the whole "1.M" or "11.M" or "10.M"
                            # thing. res_m should be 21 bits long, including
                            # the leading 1, but if it's 22 bits long,
                            # we will readjust later.
                            res_m = m1 * m2 
                            # Aligning the exponents so that they
                            # can be positive or negative, from
                            # -15 to +16. And yes, the resulting
                            # exponent could be up to 47 if the
                            # numbers are large, so in that case
                            # it would overflow and return infinity.
                            res_e = e1 + e2 - 15

                            # Re-adjusting if the mantissa is too large
                            if res_m >> 20 >= 0b10:
                                res_m >>= 1
                                res_e += 1
                            
                            # rounding up or down depending on
                            # the size of the bits being rounded
                            bits_rounded_away = res_m & 0x3FF
                            res_m >>= 10
                            if bits_rounded_away >> 9:
                                res_m += 1
                            
                            # Re-adjusting again, just in case. Remember
                            # that res_m should be exactly 21 bits long.
                            if res_m >> 10 >= 0b10:
                                res_m >>= 1
                                res_e += 1
                            
                            if res_e < 0:
                                # Result was too small, so return 0
                                registers[reg_out] = res_s << 15
                                flags = [int(x) for x in [
                                    1, # ZERO
                                    res_s, # SIGN
                                    0, # CARRYBORROW
                                    0, # OVERFLOW
                                    0, # GREATERTHAN
                                    0, # DIVBYZERO
                                    not res_s # PARITY
                                ]]
                            elif res_e > 31:
                                # Result was too large, so return
                                # infinty and set the overflow bit
                                registers[reg_out] = (res_s << 15) + INF_DIGS
                                flags = [int(x) for x in [
                                    0, # ZERO
                                    res_s, # SIGN
                                    0, # CARRYBORROW
                                    1, # OVERFLOW
                                    0, # GREATERTHAN
                                    0, # DIVBYZERO
                                    res_s # PARITY
                                ]]
                            else:
                                res = (
                                    (res_s << 15)
                                    | (res_e << 10)
                                    | (res_m & 0x3FF)
                                )
                                registers[reg_out] = res
                                flags = [int(x) for x in [
                                    0, # ZERO
                                    res_s, # SIGN
                                    0, # CARRYBORROW
                                    0, # OVERFLOW
                                    0, # GREATERTHAN
                                    0, # DIVBYZERO
                                    bin(res).count("1") % 2 == 0 # PARITY
                                ]]

                    def div_floats():
                        nonlocal flags
                        res_s = s1 ^ s2

                        # Accounting for special division cases
                        if is_float_zero(in1) and not is_float_zero(in2):
                            # 0 / n
                            registers[reg_out] = res_s << 15
                            flags = [int(x) for x in [
                                1, # ZERO
                                res_s, # SIGN
                                0, # CARRYBORROW
                                0, # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                not res_s # PARITY
                            ]]
                        elif is_float_zero(in2):
                            # n / 0
                            registers[reg_out] = (res_s << 15) + INF_DIGS
                            flags = [int(x) for x in [
                                0, # ZERO
                                res_s, # SIGN
                                0, # CARRYBORROW
                                0, # OVERFLOW
                                0, # GREATERTHAN
                                1, # DIVBYZERO
                                res_s # PARITY
                            ]]
                        elif is_float_inf(in1):
                            # infinity / n
                            registers[reg_out] = (res_s << 15) + INF_DIGS
                            flags = [int(x) for x in [
                                0, # ZERO
                                res_s, # SIGN
                                0, # CARRYBORROW
                                0, # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                res_s # PARITY
                            ]]
                        elif is_float_inf(in2):
                            # n / infinity
                            registers[reg_out] = res_s << 15
                            flags = [int(x) for x in [
                                1, # ZERO
                                res_s, # SIGN
                                0, # CARRYBORROW
                                0, # OVERFLOW
                                0, # GREATERTHAN
                                0, # DIVBYZERO
                                not res_s # PARITY
                            ]]
                        else:
                            # Adjusting the quotient to be in [1, 2)
                            # and updating the exponent accordingly.
                            res_e = e1 - e2 + 15
                            if m1 < m2:
                                res_e -= 1
                                numerator = m1 << 11
                            else:
                                numerator = m1 << 10

                            res_m, remainder = divmod(numerator, m2)
                            if remainder * 2 >= m2:
                                res_m += 1

                            # Rounding can carry into the next exponent.
                            if res_m >= 1 << 11:
                                res_m >>= 1
                                res_e += 1

                            if res_e < 0:
                                # Result was too small, so return 0.
                                result = res_s << 15
                                registers[reg_out] = result
                                flags = [int(x) for x in [
                                    1, # ZERO
                                    res_s, # SIGN
                                    0, # CARRYBORROW
                                    0, # OVERFLOW
                                    0, # GREATERTHAN
                                    0, # DIVBYZERO
                                    not res_s # PARITY
                                ]]
                            elif res_e > 31:
                                # Result was too large, so return infinity.
                                result = (res_s << 15) + INF_DIGS
                                registers[reg_out] = result
                                flags = [int(x) for x in [
                                    0, # ZERO
                                    res_s, # SIGN
                                    0, # CARRYBORROW
                                    1, # OVERFLOW
                                    0, # GREATERTHAN
                                    0, # DIVBYZERO
                                    res_s # PARITY
                                ]]
                            else:
                                res = (
                                    (res_s << 15)
                                    | (res_e << 10)
                                    | (res_m & 0x3FF)
                                )
                                registers[reg_out] = res
                                flags = [int(x) for x in [
                                    0, # ZERO
                                    res_s, # SIGN
                                    0, # CARRYBORROW
                                    0, # OVERFLOW
                                    0, # GREATERTHAN
                                    0, # DIVBYZERO
                                    bin(result).count("1") % 2 == 0 # PARITY
                                ]]

                    def is_float_inf(n: int) -> bool:
                        # Masks away the sign bit and then compares
                        # the result with that mask
                        return (n & 0x7FFF) == 0x7FFF
                    
                    def is_float_zero(n: int) -> bool:
                        # Masks away the sign bit
                        return (n & 0x7FFF) == 0

                    match op:
                        case 0: # Add
                            add_floats()

                        case 1: # Sub
                            # Flipping the sign of the right term, then adding
                            s2 = int(not s2)
                            add_floats()

                        case 2: # Mul
                            mul_floats()
                                    
                        case 3: # Div
                            div_floats()

                case 5: # BARITH
                    ...
                case 6: # INTFLT
                    ...
                case 7: # SHIFT
                    ...
                case 8: # PUSHPOP
                    ...
                case 9: # SET
                    val, reg, left = fetch_arguments(8, 2, 1)

                    # Sets the value to val, 8 bits at a time
                    if left:
                        # Clearing out the bits to be replaced
                        registers[reg] &= 0x00FF
                        # Placing the value in its position
                        registers[reg] |= (val << 8)
                    else:
                        registers[reg] &= 0xFF00
                        registers[reg] |= val
                
                case 10: # MOVE
                    ...
                case 11: # JIF
                    ...
                case 12: # JREL
                    ...
                case 13:
                    ...
                case 14: # CALLRET
                    ...
                case 15: # EXIT
                    # Writing back the modified sections before closing
                    for i in range(5):
                        write_data(i, sections[i], file_lock)
                    stop.set()
                    break

            # Post-instruction boilerplate
            #time.sleep(INSTRUCTION_PERIOD) Claude says to remove this line (?)
            # Updating the CPU flags
            if flags is not None:
                cpu_flags = dict(zip(cpu_flags, flags + [1]))
            # Updating the program counter
            program_counter += 1
            program_counter %= 8192
            update_sections(0xBDF0, program_counter)

            # Aim for a steady instruction period; skip missed runs.
            next_run += INSTRUCTION_PERIOD
            now = time.monotonic()
            if next_run <= now:
                missed = int((now - next_run) // INSTRUCTION_PERIOD) + 1
                next_run += missed * INSTRUCTION_PERIOD
            
            #print((time.perf_counter() - instruction_start_time) / INSTRUCTION_PERIOD)

        # Writing the data variables to their files
        now = time.monotonic()
        if now >= next_vram_write:
            # Writing the sections back
            for i in range(5):
                write_data(i, sections[i], file_lock)
            now = time.monotonic()
            missed = int((now - next_vram_write) // FRAME_PERIOD) + 1
            next_vram_write += missed * FRAME_PERIOD

        next_wake = min(next_run, next_vram_write)
        stop.wait(max(0, next_wake - time.monotonic()))

if __name__ == "__main__":
    stop = mp.Event()
    file_lock = mp.Lock()

    # TODO: Add a Process loop for each microcontroller on the computer
    # so they can each run independently (like TIME being automatically updated
    # and blitting being done)
    
    interpreter_process = mp.Process(
        target=run_interpreter_loop,
        args=(
            #1 / (draw_frequency * instructions_per_draw),
            stop,
            file_lock
        ),
    )
    draw_process = mp.Process(
        target=run_draw_loop,
        args=(
            1 / DRAW_FREQUENCY,
            stop,
            file_lock
        ),
    )

    interpreter_process.start()
    # Offsetting the vram read and write by 1/2 of the frequency time
    # TODO: consider removing this line
    time.sleep(1 / (DRAW_FREQUENCY * 2))
    draw_process.start()

    try:
        interpreter_process.join()
        draw_process.join()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        interpreter_process.join()
        draw_process.join()
