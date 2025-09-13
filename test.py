import pygame
import sys
import random

# -----------------------------
# CONFIGURATION
# -----------------------------
WIDTH, HEIGHT = 1000, 600
FPS = 10

EXPORT_THRESHOLD = 0.8   # 80% full → allow selling
IMPORT_THRESHOLD = 0.2   # 20% empty → allow buying

# Colors
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
YELLOW = (255, 215, 0)
GREEN = (0, 200, 0)
RED = (200, 50, 50)
BLUE = (70, 130, 180)

# -----------------------------
# STATE CLASS
# -----------------------------
class EnergyState:
    def __init__(self):
        self.battery_capacity = 10.0   # kWh
        self.battery = 5.0             # kWh (start half full)
        self.grid_import_kwh = 0.0
        self.grid_export_kwh = 0.0
        self.source = "Idle"
        self.charging_from_solar = False

    def __str__(self):
        return (f"Battery: {self.battery:.2f}/{self.battery_capacity} kWh | "
                f"Import: {self.grid_import_kwh:.2f} kWh | "
                f"Export: {self.grid_export_kwh:.2f} kWh | "
                f"Source: {self.source}")

# -----------------------------
# SIMULATION LOGIC
# -----------------------------
def update_state(state, solar, load, timestep=1):
    state.charging_from_solar = False

    if solar >= load:
        # Solar covers load
        state.source = "Solar"
        surplus = solar - load

        # Charge battery first
        if state.battery < state.battery_capacity:
            charge = min(surplus, (state.battery_capacity - state.battery) / timestep)
            state.battery += charge * timestep
            surplus -= charge
            if charge > 0:
                state.charging_from_solar = True

        # Export to grid only if battery above threshold
        if (state.battery / state.battery_capacity >= EXPORT_THRESHOLD) and surplus > 0:
            state.grid_export_kwh += surplus * timestep
            state.source = "Solar+Grid Export"

    else:
        # Solar not enough → deficit
        deficit = load - solar
        if state.battery > 0:
            discharge = min(deficit, state.battery / timestep)
            state.battery -= discharge * timestep
            deficit -= discharge
            state.source = "Solar+Battery" if solar > 0 else "Battery"

        # Import if battery below threshold
        if deficit > 0 and (state.battery / state.battery_capacity <= IMPORT_THRESHOLD):
            state.grid_import_kwh += deficit * timestep
            if "Battery" in state.source:
                state.source = "Battery+Grid"
            elif solar > 0:
                state.source = "Solar+Grid"
            else:
                state.source = "Grid"

# -----------------------------
# DRAWING HELPERS
# -----------------------------
def draw_arrow(surface, start, end, color, offset=0):
    pygame.draw.line(surface, color, start, end, 4)
    # Simple arrowhead
    dx, dy = end[0]-start[0], end[1]-start[1]
    length = max((dx**2 + dy**2) ** 0.5, 1)
    ux, uy = dx/length, dy/length
    perp = (-uy, ux)
    arrow_size = 10
    points = [
        end,
        (end[0] - ux*arrow_size + perp[0]*arrow_size/2, end[1] - uy*arrow_size + perp[1]*arrow_size/2),
        (end[0] - ux*arrow_size - perp[0]*arrow_size/2, end[1] - uy*arrow_size - perp[1]*arrow_size/2)
    ]
    pygame.draw.polygon(surface, color, points)

def draw_energy_flows(surface, state):
    solar_pos = (WIDTH * 0.15, HEIGHT * 0.3)
    battery_pos = (WIDTH * 0.15, HEIGHT * 0.75)
    house_pos = (WIDTH * 0.45, HEIGHT * 0.55)
    grid_pos = (WIDTH * 0.85, HEIGHT * 0.3)  # moved farther right

    # Always show solar -> house if solar is generating
    solar_to_house = state.source.startswith("Solar") or "Grid Export" in state.source
    solar_to_battery = state.charging_from_solar
    solar_to_grid = "Grid Export" in state.source
    battery_to_house = "Battery" in state.source
    grid_to_house = "Grid" in state.source

    if solar_to_house: draw_arrow(surface, solar_pos, house_pos, YELLOW)
    if solar_to_battery: draw_arrow(surface, solar_pos, battery_pos, GREEN)
    if solar_to_grid: draw_arrow(surface, solar_pos, grid_pos, BLUE)
    if battery_to_house: draw_arrow(surface, battery_pos, house_pos, GREEN)
    if grid_to_house: draw_arrow(surface, grid_pos, house_pos, RED)

    # Draw nodes (simple circles for now)
    pygame.draw.circle(surface, YELLOW, solar_pos, 30)
    pygame.draw.circle(surface, GREEN, battery_pos, 30)
    pygame.draw.circle(surface, WHITE, house_pos, 30)
    pygame.draw.circle(surface, BLUE, grid_pos, 30)

    font = pygame.font.SysFont("monospace", 18, bold=True)
    surface.blit(font.render("Solar", True, BLACK), (solar_pos[0]-20, solar_pos[1]-10))
    surface.blit(font.render("Battery", True, BLACK), (battery_pos[0]-30, battery_pos[1]-10))
    surface.blit(font.render("House", True, BLACK), (house_pos[0]-25, house_pos[1]-10))
    surface.blit(font.render("Grid", True, BLACK), (grid_pos[0]-20, grid_pos[1]-10))

# -----------------------------
# MAIN LOOP
# -----------------------------
def main():
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("Smart Solar-Grid Switching")
    clock = pygame.time.Clock()

    state = EnergyState()

    running = True
    time_step = 0

    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

        # Fake "real" scenario: solar peaks midday, load fluctuates
        hour = (time_step % 24)
        solar = max(0, -((hour-12)**2) + 100) / 20  # parabola peaking at noon
        load = random.uniform(2, 6) if 8 <= hour <= 22 else random.uniform(0.5, 2)

        update_state(state, solar, load)

        # Draw
        screen.fill((240, 240, 240))
        draw_energy_flows(screen, state)

        font = pygame.font.SysFont("monospace", 20)
        text_y = 20
        for line in [
            f"Hour: {hour}:00",
            f"Solar Gen: {solar:.2f} kWh",
            f"Load: {load:.2f} kWh",
            f"Battery: {state.battery:.2f}/{state.battery_capacity} kWh",
            f"Grid Import: {state.grid_import_kwh:.2f} kWh",
            f"Grid Export: {state.grid_export_kwh:.2f} kWh",
            f"Source: {state.source}"
        ]:
            screen.blit(font.render(line, True, BLACK), (20, text_y))
            text_y += 25

        pygame.display.flip()
        clock.tick(FPS)
        time_step += 1

    pygame.quit()
    sys.exit()

if __name__ == "__main__":
    main()
