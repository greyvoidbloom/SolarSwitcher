import pygame
import sys
import math
import threading

from collections import deque
from flask import Flask, jsonify
import os
import random

# Create Flask app instance
app = Flask(__name__)

# --------- Pygame Initialization ---------
pygame.init()
WIDTH, HEIGHT = 1175, 650
# Set the display mode to be resizable
screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.RESIZABLE)
pygame.display.set_caption("Smart Solar–Grid Switching Simulator")

# Pygame clock and fonts
clock = pygame.time.Clock()
font = pygame.font.SysFont("Arial", 20)
small_font = pygame.font.SysFont("Arial", 16)

# Colors
WHITE = (255, 255, 255)
LIGHT_GRAY = (230, 230, 230)
BLACK = (0, 0, 0)
YELLOW = (255, 215, 0)
GREEN = (0, 200, 0)
RED = (200, 0, 0)
BLUE = (0, 120, 255)
DARK_GRAY = (50, 50, 50)
GRID_COLOR = (255, 100, 0)
LOAD_COLOR = (150, 50, 200)

# --------- Seasons ---------
seasons = {
    "Summer": {"solar_peak": 8, "load_profile": [0.6, 0.8, 1.0, 1.5, 2.0, 2.5, 3.0, 2.8, 2.5, 2.0, 1.5, 1.0]},
    "Winter": {"solar_peak": 5, "load_profile": [0.5, 0.6, 0.7, 1.0, 1.2, 1.5, 1.8, 1.6, 1.2, 1.0, 0.8, 0.6]},
    "Monsoon": {"solar_peak": 3, "load_profile": [0.7, 0.9, 1.2, 1.8, 2.2, 2.8, 3.2, 2.9, 2.5, 2.0, 1.5, 1.2]}
}
season_names = list(seasons.keys())

# --------- Time-of-Use (ToU) Tariffs (₹ per kWh) ---------
TOU_TARIFFS = {
    "peak": {"start": 18, "end": 22, "import_cost": 10, "export_price": 8},
    "shoulder": {"start": 10, "end": 18, "import_cost": 8, "export_price": 3},
    "off-peak": {"start": 0, "end": 10, "import_cost": 5, "export_price": 2},
}

# Battery efficiency and rates
CHARGE_EFFICIENCY = 1
DISCHARGE_EFFICIENCY = 0.9
MAX_BATTERY_CHARGE_RATE = 0.7
MAX_BATTERY_DISCHARGE_RATE = 1.0
EXPORT_THRESHOLD = 0.5  # 80% battery → allow selling
IMPORT_THRESHOLD = 0.2  # 30% battery → allow buying


# Arrow animation
arrow_offset = 0

# --------- Data Logging for API ---------
history_size = 50
time_history = deque(maxlen=history_size)
solar_history = deque(maxlen=history_size)
load_history = deque(maxlen=history_size)
battery_history = deque(maxlen=history_size)
savings_history = deque(maxlen=history_size)
grid_export_history = deque(maxlen=history_size)
grid_import_history = deque(maxlen=history_size)
tariff_history = deque(maxlen=history_size)

# --------- Classes ---------
class State:
    def __init__(self):
        self.hour = 0.0
        self.battery = 7.0
        self.battery_capacity = 10.0
        self.grid_import_kwh = 0.0
        self.grid_export_kwh = 0.0
        self.savings = 0.0
        self.source = "N/A"
        self.current_season_index = 0
        self.charging_from_solar = False

    @property
    def season(self):
        return season_names[self.current_season_index]

    def get_current_tariff(self):
        for name, tariff in TOU_TARIFFS.items():
            if tariff["start"] <= self.hour < tariff["end"]:
                return name, tariff["import_cost"], tariff["export_price"]
        return "off-peak", TOU_TARIFFS["off-peak"]["import_cost"], TOU_TARIFFS["off-peak"]["export_price"]

class Appliance:
    def __init__(self, name, load, on=False, key=None):
        self.name = name
        self.load = load
        self.on = on
        self.key = key

    def toggle(self):
        self.on = not self.on

class ApplianceManager:
    def __init__(self):
        self.appliances = {
            "Fridge": Appliance("Fridge", 0.3, on=True, key=pygame.K_f),
            "Lights": Appliance("Lights", 0.5, on=True, key=pygame.K_l),
            "AC": Appliance("AC", 1.5, on=False, key=pygame.K_a)
        }

    def get_total_load(self):
        return sum(app.load for app in self.appliances.values() if app.on)

    def toggle_by_key(self, key):
        for app in self.appliances.values():
            if app.key == key:
                app.toggle()

# --------- Global Instances ---------
state = State()
appliance_manager = ApplianceManager()
time_speed = 0.3

# --------- Logic Functions ---------
def get_solar_generation(season, hour):
    peak = seasons[season]["solar_peak"]
    if 6 <= hour <= 18:
        return peak * math.sin(math.pi * (hour - 6) / 12)
    return 0

def get_base_load(season, hour):
    profile = seasons[season]["load_profile"]
    return profile[int(hour) % 12]

def update_state(dt):
    """
    Smart controller (deterministic, smoother).
    - If no appliances ON → don't discharge battery, focus on charging + selling.
    - If appliances ON → discharge to avoid imports, but not aggressively outside peak.
    - Prefer selling during peak hours if battery not critically low.
    """

    # --- config ---
    H = 6
    min_sell_chunk = 0.01
    roundtrip_eff = CHARGE_EFFICIENCY * DISCHARGE_EFFICIENCY

    # thresholds (no jitter now)
    dynamic_export_threshold = EXPORT_THRESHOLD
    dynamic_import_threshold = IMPORT_THRESHOLD

    # 1) current measurements
    solar = get_solar_generation(state.season, state.hour)
    base_load = get_base_load(state.season, state.hour)
    appliance_load = appliance_manager.get_total_load()
    total_load = base_load + appliance_load

    tariff_name, import_cost_now, export_price_now = state.get_current_tariff()

    # reset per-step counters
    state.grid_import_kwh = 0.0
    state.grid_export_kwh = 0.0
    state.charging_from_solar = False

    need_kwh = total_load * dt
    solar_kwh = solar * dt
    appliances_on = appliance_load > 1e-6

    # bookkeeping
    supplied_by_solar = 0.0
    supplied_by_batt = 0.0
    sold_now = 0.0
    imported_now = 0.0

    # ---------- CASE A: solar >= load ----------
    if solar_kwh >= need_kwh:
        supplied_by_solar = need_kwh
        surplus = solar_kwh - need_kwh
        state.source = "Solar"

        is_current_peak = (18 <= state.hour < 22)

        if not appliances_on:
            # --- No appliances ON: focus on sell + charge ---
            if surplus > 0:
                # fill battery first if not full
                if state.battery < state.battery_capacity:
                    max_charge = min(MAX_BATTERY_CHARGE_RATE * dt, state.battery_capacity - state.battery)
                    charge_in = min(surplus, max_charge)
                    if charge_in > 0:
                        state.battery += charge_in * CHARGE_EFFICIENCY
                        state.charging_from_solar = True
                        surplus -= charge_in
                # sell leftover surplus
                if surplus >= min_sell_chunk:
                    state.grid_export_kwh += surplus
                    state.savings += surplus * export_price_now
                    sold_now = surplus
                    surplus = 0.0
                    state.source = "Solar+Grid Export"

        else:
            # --- Appliances ON ---
            if is_current_peak:
                # prioritize selling
                sell_amt = surplus
                soc = state.battery / state.battery_capacity if state.battery_capacity > 0 else 0.0
                if soc < dynamic_export_threshold:
                    # keep a little to charge
                    charge_cap = min(MAX_BATTERY_CHARGE_RATE * dt, state.battery_capacity - state.battery)
                    charge_in = min(sell_amt, charge_cap)
                    if charge_in > 0:
                        state.battery += charge_in * CHARGE_EFFICIENCY
                        state.charging_from_solar = True
                        sell_amt -= charge_in
                if sell_amt >= min_sell_chunk:
                    state.grid_export_kwh += sell_amt
                    state.savings += sell_amt * export_price_now
                    sold_now = sell_amt
                    surplus -= sell_amt
                    state.source = "Solar+Grid Export"
            else:
                # non-peak: store then maybe sell
                if state.battery < state.battery_capacity:
                    max_charge = min(MAX_BATTERY_CHARGE_RATE * dt, state.battery_capacity - state.battery)
                    charge_in = min(surplus, max_charge)
                    if charge_in > 0:
                        state.battery += charge_in * CHARGE_EFFICIENCY
                        state.charging_from_solar = True
                        surplus -= charge_in
                if surplus >= min_sell_chunk and (state.battery / state.battery_capacity) >= dynamic_export_threshold:
                    state.grid_export_kwh += surplus
                    state.savings += surplus * export_price_now
                    sold_now = surplus
                    surplus = 0.0
                    state.source = "Solar+Grid Export"

    # ---------- CASE B: solar < load ----------
    else:
        supplied_by_solar = solar_kwh
        deficit = need_kwh - solar_kwh
        state.source = "Solar" if solar_kwh > 0 else "N/A"

        is_current_peak = (18 <= state.hour < 22)

        # only discharge if appliances ON
        if appliances_on:
            discharge_allowed = min(MAX_BATTERY_DISCHARGE_RATE * dt, state.battery)
            discharge_amount = 0.0
            if is_current_peak or import_cost_now >= 9:  # high cost
                discharge_amount = min(deficit, discharge_allowed)
            else:
                discharge_amount = min(deficit, discharge_allowed * 0.5)

            if discharge_amount > 0:
                state.battery -= discharge_amount / DISCHARGE_EFFICIENCY
                supplied_by_batt = discharge_amount
                deficit -= discharge_amount
                state.source = "Battery" if solar_kwh <= 0 else "Solar+Battery"

        # imports if deficit remains
        if deficit > 1e-6:
            state.grid_import_kwh += deficit
            imported_now = deficit
            state.savings -= deficit * import_cost_now
            if supplied_by_batt > 0:
                state.source = "Battery+Grid"
            elif solar_kwh > 0:
                state.source = "Solar+Grid"
            else:
                state.source = "Grid"

    # ---- accounting ----
    avoided = supplied_by_solar + supplied_by_batt
    avoided_net = max(0.0, avoided - sold_now)
    state.savings += avoided_net * import_cost_now

    # clamp battery
    state.battery = max(0.0, min(state.battery, state.battery_capacity))

    # advance time and log
    state.hour = (state.hour + dt) % 24
    time_history.append(state.hour)
    solar_history.append(solar)
    load_history.append(total_load)
    battery_history.append(state.battery)
    savings_history.append(state.savings)
    grid_export_history.append(state.grid_export_kwh)
    grid_import_history.append(state.grid_import_kwh)
    tariff_history.append(tariff_name)

    return solar, total_load, tariff_name

# --------- Drawing Functions ---------
def draw_solar_panel(x, y, w, h):
    pygame.draw.rect(screen, BLUE, (x, y, w, h), border_radius=int(w * 0.05))
    for i in range(1, 5):
        pygame.draw.line(screen, LIGHT_GRAY, (x + i * w / 5, y), (x + i * w / 5, y + h), 1)
    label = font.render("Solar Panel", True, WHITE)
    text_rect = label.get_rect(center=(x + w // 2, y + h // 2))
    screen.blit(label, text_rect)

def draw_house(x, y, w, h):
    pygame.draw.rect(screen, (200, 180, 150), (x, y, w, h), border_radius=int(w * 0.07))
    pygame.draw.polygon(screen, (150, 75, 0), [(x, y), (x + w // 2, y - h * 0.4), (x + w, y)])
    pygame.draw.rect(screen, (100, 180, 255), (x + w * 0.125, y + h * 0.28, w * 0.18, h * 0.28))
    pygame.draw.rect(screen, (100, 180, 255), (x + w * 0.68, y + h * 0.28, w * 0.18, h * 0.28))
    pygame.draw.rect(screen, (120, 60, 20), (x + w // 2 - w * 0.125, y + h - h * 0.35, w * 0.25, h * 0.35))
    label = font.render("House", True, BLACK)
    text_rect = label.get_rect(center=(x + w // 2, y + h + h * 0.1))
    screen.blit(label, text_rect)

def draw_battery(x, y, w, h, charge, capacity):
    pygame.draw.rect(screen, DARK_GRAY, (x, y, w, h), border_radius=int(w * 0.15))
    charge_h = int((charge / capacity) * (h - 20))
    pygame.draw.rect(screen, GREEN, (x + 10, y + h - 10 - charge_h, w - 20, charge_h), border_radius=int(w * 0.1))
    pygame.draw.rect(screen, DARK_GRAY, (x + w // 2 - 10, y - 15, 20, 15), border_radius=4)
    label = font.render("Battery", True, BLACK)
    text_rect = label.get_rect(center=(x + w // 2, y + h + h * 0.1))
    screen.blit(label, text_rect)
    charge_text = small_font.render(f"{charge:.2f} / {capacity} kWh", True, BLACK)
    text_rect = charge_text.get_rect(center=(x + w // 2, y + h + h * 0.25))
    screen.blit(charge_text, text_rect)

def draw_grid(x, y, w, h):
    pygame.draw.rect(screen, (100, 100, 100), (x + w * 0.33, y + h * 0.25, w * 0.33, h * 0.62))
    pygame.draw.line(screen, (150, 150, 150), (x, y + h * 0.25), (x + w, y + h * 0.25), 5)
    pygame.draw.line(screen, (150, 150, 150), (x + w * 0.16, y + h * 0.125), (x + w * 0.83, y + h * 0.125), 5)
    pygame.draw.line(screen, (50, 50, 50), (x + w * 0.5, y + h * 0.87), (x + w * 0.5, y + h + h * 0.125), 3)
    label = font.render("Grid", True, BLACK)
    text_rect = label.get_rect(center=(x + w // 2, y + h + h * 0.1))
    screen.blit(label, text_rect)

def draw_arrow(start, end, color):
    global arrow_offset
    pygame.draw.line(screen, color, start, end, 8)
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length = math.hypot(dx, dy)
    if length == 0: return
    
    pos = (arrow_offset % length)
    base_x = start[0] + dx * pos / length
    base_y = start[1] + dy * pos / length
    
    angle = math.atan2(dy, dx)
    p1 = (base_x - 15 * math.cos(angle - math.pi / 6), base_y - 15 * math.sin(angle - math.pi / 6))
    p2 = (base_x - 15 * math.cos(angle + math.pi / 6), base_y - 15 * math.sin(angle + math.pi / 6))
    
    pygame.draw.polygon(screen, color, [(base_x, base_y), p1, p2])

def draw_energy_flows(state, width, height):
    global arrow_offset
    arrow_offset = (arrow_offset + 4) % 1000
    
    solar_pos = (width * 0.15, height * 0.3)
    battery_pos = (width * 0.15, height * 0.75)
    house_pos = (width * 0.45, height * 0.55)
    grid_pos = (width * 0.67, height * 0.3)  # moved slightly left

    # --- Arrow logic ---
    solar_to_house = state.source.startswith("Solar") or "Grid Export" in state.source
    solar_to_battery = state.charging_from_solar
    solar_to_grid = "Grid Export" in state.source

    battery_to_house = state.source.startswith("Battery") or state.source.startswith("Battery+")
    # only draw grid → house if grid is explicitly part of the source
    grid_to_house = state.source == "Grid" or state.source == "Battery+Grid"

    # --- Draw arrows ---
    if solar_to_house:
        draw_arrow(solar_pos, house_pos, YELLOW)
    if solar_to_battery:
        draw_arrow(solar_pos, battery_pos, GREEN)
    if solar_to_grid:
        draw_arrow(solar_pos, grid_pos, BLUE)
    if battery_to_house:
        draw_arrow(battery_pos, house_pos, GREEN)
    if grid_to_house:
        draw_arrow(grid_pos, house_pos, RED)



def draw_dashboard(state, solar, load, current_tariff, width, height):
    dashboard_width = int(width * 0.25)  # right 25% of screen
    dashboard_x = width - dashboard_width
    pygame.draw.rect(screen, LIGHT_GRAY, (dashboard_x, 0, dashboard_width, height))
    
    y = 30
    line_spacing = 30
    x_offset = dashboard_x + 20  # margin
    
    lines = [
        f"Season: {state.season}",
        f"Time: {int(state.hour):02d}:{int((state.hour % 1) * 60):02d}",
        f"Current Tariff: {current_tariff.upper()}",
        f"Solar Gen: {solar:.2f} kW",
        f"Total Load: {load:.2f} kW",
        f"Battery: {state.battery:.2f} / {state.battery_capacity} kWh",
        f"Grid Import: {state.grid_import_kwh:.2f} kWh",
        f"Grid Export: {state.grid_export_kwh:.2f} kWh",
        f"Total Savings: R{state.savings:.2f}",
        f"Energy Source: {state.source}",
    ]
    
    for line in lines:
        txt = font.render(line, True, BLACK)
        screen.blit(txt, (x_offset, y))
        y += line_spacing

    y += 20
    txt_heading = font.render("Appliance Controls:", True, BLACK)
    screen.blit(txt_heading, (x_offset, y))
    y += line_spacing

    for name, app in appliance_manager.appliances.items():
        status = "ON" if app.on else "OFF"
        color = GREEN if app.on else RED
        txt = font.render(f"[{name[0]}] {name}: {status}", True, color)
        screen.blit(txt, (x_offset, y))
        y += line_spacing
    
    y += 20
    instructions = ["[S] Switch Season", "[Q] Quit"]
    for line in instructions:
        txt = small_font.render(line, True, BLACK)
        screen.blit(txt, (x_offset, y))
        y += 22

# API endpoint to serve the data
@app.route('/data')
def get_data():
    data = {
        'time': list(time_history),
        'solar_gen': list(solar_history),
        'total_load': list(load_history),
        'battery_charge': list(battery_history),
        'total_savings': list(savings_history),
        'grid_export': list(grid_export_history),
        'grid_import': list(grid_import_history),
        'tariff': list(tariff_history)
    }
    return jsonify(data)

# Flask server thread
def run_flask():
    app.run(port=5000)

# --------- Main Loop ---------
def main():
    # Start the Flask server in a separate thread
    flask_thread = threading.Thread(target=run_flask)
    flask_thread.daemon = True # Daemon threads are terminated with the main program
    flask_thread.start()

    running = True
    while running:
        dt = time_speed / 30.0
        
        # Handle events
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_s:
                    state.current_season_index = (state.current_season_index + 1) % len(season_names)
                elif event.key == pygame.K_q:
                    running = False
                else:
                    appliance_manager.toggle_by_key(event.key)
            elif event.type == pygame.VIDEORESIZE:
                new_width, new_height = event.size
                pygame.display.set_mode((new_width, new_height), pygame.RESIZABLE)

        # Update state
        solar, load, current_tariff = update_state(dt)

        # --- Drawing ---
        screen.fill(WHITE)
        
        width, height = screen.get_size()
        
        # Dynamic positions and sizes
        solar_w, solar_h = width * 0.127, height * 0.123
        solar_x, solar_y = width * 0.1, height * 0.2
        draw_solar_panel(solar_x, solar_y, solar_w, solar_h)

        battery_w, battery_h = width * 0.07, height * 0.215
        battery_x, battery_y = width * 0.1, height * 0.6
        draw_battery(battery_x, battery_y, battery_w, battery_h, state.battery, state.battery_capacity)
        
        house_w, house_h = width * 0.145, height * 0.2
        house_x, house_y = width * 0.4, height * 0.45
        draw_house(house_x, house_y, house_w, house_h)
        
        grid_w, grid_h = width * 0.05, height * 0.15
        grid_x, grid_y = width * 0.65, height * 0.2
        draw_grid(grid_x, grid_y, grid_w, grid_h)
        
        draw_energy_flows(state, width, height)
        draw_dashboard(state, solar, load, current_tariff, width, height)

        pygame.display.update()
        clock.tick(30)

    # Clean up
    pygame.quit()
    sys.exit()

if __name__ == "__main__":
    main()
