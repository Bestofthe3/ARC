"""Converts Arc Assembly instructions in `program.txt` to hexadecimal
machine code instructions that can be pasted into memory.bin."""

def compile():
    with open("Compiler (Arc Assembly)/program.txt", 'r') as program:
        lines = program.readlines()
        res = 0
        for i, line in enumerate(lines):
            tokens = line.upper().split()
            
            for j, token in enumerate(tokens):
                # Checking for and removing comments
                if token[0] == '~':
                    del tokens[j:]
                    break

                # Converting hex and binary to normal integers
                if token[0] == 'X':
                    tokens[j] = int(token[1:], 16)
                elif token[0] == 'B':
                    tokens[j] = int(token[1:], 2)

            # Not counting empty lines
            if not tokens:
                continue

            opcode = tokens[0]

            res <<= 16 # Every instruction is 16 bits long

            match opcode:
                case "NOP":
                    pass
                case "READ":
                    res |= int(f"0001{int(int(tokens[1])):02b}{int(tokens[2]):02b}00000000", 2)
                case "WRITE":
                    res |= int(f"0010{int(tokens[1]):02b}{int(tokens[2]):02b}00000000", 2)
                case "IARITH":
                    res |= int(f"0011{int(tokens[1]):02b}{int(tokens[2]):02b}{int(tokens[3]):02b}{int(tokens[4]):02b}{int(tokens[5]):01b}000", 2)
                case "FARITH":
                    res |= int(f"0100{int(tokens[1]):02b}{int(tokens[2]):02b}{int(tokens[3]):02b}{int(tokens[4]):02b}0000", 2)
                case "BARITH":
                    res |= int(f"0101{int(tokens[1]):02b}{int(tokens[2]):02b}{int(tokens[3]):02b}{int(tokens[4]):02b}0000", 2)
                case "INTFLT":
                    res |= int(f"0110{int(tokens[1]):02b}{int(tokens[2]):02b}{int(tokens[3]):01b}0000000", 2)
                case "SHIFT":
                    res |= int(f"0111{int(tokens[1]):02b}{int(tokens[2]):02b}{int(tokens[3]):01b}{int(tokens[4]):01b}{int(tokens[5]):01b}00000", 2)
                case "PUSHPOP":
                    res |= int(f"1000{int(tokens[1]):02b}{int(tokens[2]):01b}000000000", 2)
                case "SET":
                    res |= int(f"1001{int(tokens[1]):08b}{int(tokens[2]):02b}{int(tokens[3]):01b}0", 2)
                case "MOVE":
                    res |= int(f"1010{int(tokens[1]):02b}{int(tokens[2]):02b}00000000", 2)
                case "JIF":
                    res |= int(f"1011{int(tokens[1]):03b}{int(tokens[2]):01b}{int(tokens[3]):02b}000000", 2)
                case "JREL":
                    res |= int(f"1100{int(tokens[1]):03b}{int(tokens[2]):01b}{int(tokens[3]):08b}", 2)
                # case "(PUT THE NEXT OPCODE HERE)":
                #     ...
                case "CALLRET":
                    res |= int(f"1110{int(tokens[1]):01b}{int(tokens[2]):02b}000000000", 2)
                case "HALT":
                    res |= int(f"1111000000000000", 2)
                case _:
                    raise ValueError("invalid Arc Assembly instruction: " + line)
        
        return res

print(hex(compile()))