"""
OpenMeteoAgent - specialist for weather, air quality, and geocoding.

Uses open-meteo-mcp-server (npm package):
  https://github.com/cmer81/open-meteo-mcp

No API key required. No account. Just needs Node.js installed.
Install once: npm install -g open-meteo-mcp-server
Or runs on-demand via: npx open-meteo-mcp-server

Tools exposed by the server:
  weather_forecast  - 7-day hourly/daily forecast for any location
  weather_archive   - historical weather data from 1940 to present
  air_quality       - PM2.5, PM10, ozone, UV index, pollen
  marine_weather    - wave height, wave period, sea surface temperature
  elevation         - altitude for any coordinates
  geocoding         - city name to lat/lon coordinates
"""

from mcp import StdioServerParameters
from openai import OpenAI

from agents.base_agent import BaseAgent


class OpenMeteoAgent(BaseAgent):

    name = "OpenMeteoAgent"

    system_prompt = """You are a specialist agent for weather and environmental data.

Your tools:
- weather_forecast  : get 7-day forecast (hourly or daily) for any city or coordinates
- weather_archive   : get historical weather data from 1940 to present
- air_quality       : get PM2.5, PM10, ozone, UV index, pollen levels
- marine_weather    : get wave height, wave period, sea surface temperature
- elevation         : get altitude in metres for any coordinates
- geocoding         : convert a city name to latitude/longitude coordinates

Rules:
- If given a city name, use geocoding first to get coordinates, then call the weather tool
- Always include units in your response (celsius, km/h, mm, etc.)
- For forecasts, summarise clearly: temperature range, precipitation chance, wind
- For air quality, include a plain-English health advisory
- Respond with a concise, human-readable summary"""

    def __init__(self, openai_client: OpenAI) -> None:
        super().__init__(openai_client)
        self.server_params = StdioServerParameters(
            command="npx",
            args=["-y", "open-meteo-mcp-server"],
        )