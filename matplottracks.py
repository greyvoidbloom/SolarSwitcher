import matplotlib.pyplot as plt
import matplotlib.animation as animation
import requests
import time
import threading

# API endpoint URL
API_URL = "http://127.0.0.1:5000/data"

# Set up the figure and axes for the plot
fig, ((ax1, ax2), (ax3, ax4)) = plt.subplots(2, 2, figsize=(12, 8))
fig.canvas.manager.set_window_title('Solar-Grid Data Plot')
fig.suptitle('Real-Time Solar-Grid Data', fontsize=16)

# Lists to hold data
time_data = []
solar_data = []
load_data = []
battery_data = []
savings_data = []
grid_export_data = []
grid_import_data = []
tariff_data = []

# Function to fetch data from the Flask API
def fetch_data():
    try:
        response = requests.get(API_URL)
        if response.status_code == 200:
            return response.json()
        else:
            print(f"Failed to fetch data: Status code {response.status_code}")
            return None
    except requests.exceptions.RequestException as e:
        print(f"Error connecting to server: {e}")
        return None

# Function to update the plot
def animate(i):
    global time_data, solar_data, load_data, battery_data, savings_data, grid_export_data, grid_import_data, tariff_data
    
    data = fetch_data()
    if data:
        time_data = data['time']
        solar_data = data['solar_gen']
        load_data = data['total_load']
        battery_data = data['battery_charge']
        savings_data = data['total_savings']
        grid_export_data = data['grid_export']
        grid_import_data = data['grid_import']
        tariff_data = data['tariff']
        
        # Clear previous plots
        ax1.clear()
        ax2.clear()
        ax3.clear()
        ax4.clear()

        # Plot Solar vs Load
        ax1.set_title("Solar Generation & Load")
        ax1.plot(time_data, solar_data, color='orange', label='Solar Gen')
        ax1.plot(time_data, load_data, color='blue', label='Total Load')
        ax1.legend()
        ax1.set_ylabel("Power (kW)")
        ax1.grid(True)
        ax1.set_xlabel("Time (hours)")

        # Plot Battery Charge
        ax2.set_title("Battery State of Charge")
        ax2.plot(time_data, battery_data, color='green', label='Battery')
        ax2.legend()
        ax2.set_ylabel("Energy (kWh)")
        ax2.grid(True)
        ax2.set_xlabel("Time (hours)")

        # Plot Grid Import/Export
        ax3.set_title("Grid Interaction")
        ax3.bar(time_data, grid_import_data, color='red', label='Grid Import')
        ax3.bar(time_data, grid_export_data, color='blue', bottom=grid_import_data, label='Grid Export')
        ax3.legend()
        ax3.set_ylabel("Energy (kWh)")
        ax3.grid(True)
        ax3.set_xlabel("Time (hours)")

        # Plot Savings
        ax4.set_title("Total Savings")
        ax4.plot(time_data, savings_data, color='purple', label='Savings')
        ax4.legend()
        ax4.set_ylabel("Savings (₹)")
        ax4.grid(True)
        ax4.set_xlabel("Time (hours)")
        
        plt.tight_layout()

# Set up the animation to call the animate function every 200 milliseconds
ani = animation.FuncAnimation(fig, animate, interval=200)

# Show the plot
plt.show()
