"""Minimal PCA9685 driver using only the standard library (/dev/i2c-N)."""
import os
import time

MODE1, MODE2, LED0, ALL_OFF_H, PRESCALE = 0x00, 0x01, 0x06, 0xFD, 0xFE
SLEEP, AUTO_INC, RESTART, TOTEM_POLE, FULL_OFF = 0x10, 0x20, 0x80, 0x04, 0x10
I2C_SLAVE = 0x0703
FRAME_US = 20000                                   # 50 Hz, the usual hobby servo frame
PRESCALE_50HZ = round(25_000_000 / (4096 * 50)) - 1


class BoardError(Exception):
    pass


class PCA9685:
    simulated = False

    def __init__(self, bus=1, address=0x40):
        import fcntl  # Linux only, so simulation still works on Windows
        path = "/dev/i2c-%d" % bus
        try:
            self.fd = os.open(path, os.O_RDWR)
        except FileNotFoundError:
            raise BoardError("%s doesn't exist, so I2C is switched off. Run: sudo raspi-config nonint do_i2c 0" % path)
        except PermissionError:
            raise BoardError("No permission to use %s. Run: sudo usermod -aG i2c $USER, then log out and back in" % path)
        try:
            fcntl.ioctl(self.fd, I2C_SLAVE, address)
            self._setup()
        except OSError as e:
            os.close(self.fd)
            raise BoardError("No answer from the servo board at 0x%02x (%s). Check VCC, GND, SDA and SCL" % (address, e.strerror))
        except BoardError:
            os.close(self.fd)
            raise

    def _write(self, reg, *data):
        os.write(self.fd, bytes((reg,) + data))

    def _read(self, reg):
        os.write(self.fd, bytes((reg,)))
        return os.read(self.fd, 1)[0]

    def _setup(self):
        self.all_off()                              # before anything else: no servo gets a pulse
        self._write(MODE1, SLEEP | AUTO_INC)        # the prescaler can only be set while asleep
        self._write(PRESCALE, PRESCALE_50HZ)
        self._write(MODE2, TOTEM_POLE)
        self._write(MODE1, AUTO_INC)
        time.sleep(0.005)                           # oscillator start-up
        if not self.healthy():
            raise BoardError("Something answered on I2C but it doesn't behave like a PCA9685")

    def healthy(self):
        """False if the board lost power and reset itself behind our back."""
        return self._read(PRESCALE) == PRESCALE_50HZ and not self._read(MODE1) & SLEEP

    def pulse(self, channel, us):
        ticks = round(us * 4096 / FRAME_US)
        self._write(LED0 + 4 * channel, 0, 0, ticks & 0xFF, ticks >> 8)

    def off(self, channel):
        self._write(LED0 + 4 * channel, 0, 0, 0, FULL_OFF)

    def all_off(self):
        self._write(ALL_OFF_H, FULL_OFF)

    def close(self):
        os.close(self.fd)


class SimBoard:
    """Stands in for the board. Records what a real one would be outputting."""
    simulated = True

    def __init__(self):
        self.out = {}

    def healthy(self):
        return True

    def pulse(self, channel, us):
        self.out[channel] = us

    def off(self, channel):
        self.out.pop(channel, None)

    def all_off(self):
        self.out.clear()

    def close(self):
        pass
