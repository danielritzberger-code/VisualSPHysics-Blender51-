// SPDX-License-Identifier: GPL-3.0-or-later

#include "DiffuseCalculator.h"
#include "SimulationParams.h"

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <regex>
#include <stdexcept>
#include <string>

namespace {

using Config = std::map<std::string, std::map<std::string, std::string>>;

std::string trim(std::string value) {
  const auto first = value.find_first_not_of(" \t\r\n");
  if (first == std::string::npos)
    return {};
  const auto last = value.find_last_not_of(" \t\r\n");
  return value.substr(first, last - first + 1);
}

Config readIni(const std::string &fileName) {
  std::ifstream input(fileName);
  if (!input)
    throw std::runtime_error("Cannot open config: " + fileName);
  Config config;
  std::string section, line;
  while (std::getline(input, line)) {
    line = trim(line);
    if (line.empty() || line[0] == '#' || line[0] == ';')
      continue;
    if (line.front() == '[' && line.back() == ']') {
      section = trim(line.substr(1, line.size() - 2));
      continue;
    }
    const auto equals = line.find('=');
    if (equals == std::string::npos || section.empty())
      continue;
    config[section][trim(line.substr(0, equals))] = trim(line.substr(equals + 1));
  }
  return config;
}

const std::string &required(const Config &config, const std::string &section,
                            const std::string &key) {
  const auto sectionIt = config.find(section);
  if (sectionIt == config.end() || !sectionIt->second.count(key))
    throw std::runtime_error("Missing [" + section + "] " + key);
  return sectionIt->second.at(key);
}

bool boolean(const Config &config, const std::string &section,
             const std::string &key, bool fallback = false) {
  const auto sectionIt = config.find(section);
  if (sectionIt == config.end() || !sectionIt->second.count(key))
    return fallback;
  std::string value = sectionIt->second.at(key);
  std::transform(value.begin(), value.end(), value.begin(),
                 [](unsigned char c) { return std::tolower(c); });
  return value == "1" || value == "true" || value == "yes" || value == "on";
}

double number(const Config &config, const std::string &section,
              const std::string &key) {
  return std::stod(required(config, section, key));
}

double optionalNumber(const Config &config, const std::string &section,
                      const std::string &key, double fallback) {
  const auto sectionIt = config.find(section);
  if (sectionIt == config.end() || !sectionIt->second.count(key))
    return fallback;
  return std::stod(sectionIt->second.at(key));
}

int integer(const Config &config, const std::string &section,
            const std::string &key) {
  return std::stoi(required(config, section, key));
}

std::string readText(const std::string &fileName) {
  std::ifstream input(fileName);
  if (!input)
    throw std::runtime_error("Cannot open XML: " + fileName);
  return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}

double xmlAttribute(const std::string &xml, const std::string &tag,
                    const std::string &attribute = "value") {
  const std::regex expression("<" + tag + "\\b[^>]*\\b" + attribute +
                              "=\"([^\"]+)\"");
  std::smatch match;
  if (!std::regex_search(xml, match, expression))
    throw std::runtime_error("Cannot find <" + tag + "> " + attribute + " in XML");
  return std::stod(match[1].str());
}

double xmlParameter(const std::string &xml, const std::string &key) {
  const std::regex expression("<parameter\\b(?=[^>]*\\bkey=\"" + key +
                              "\")(?=[^>]*\\bvalue=\"([^\"]+)\")[^>]*/?>");
  std::smatch match;
  if (!std::regex_search(xml, match, expression))
    throw std::runtime_error("Cannot find XML parameter " + key);
  return std::stod(match[1].str());
}

SimulationParams makeParams(const Config &config) {
  SimulationParams sp{};
  sp.dataPath = required(config, "PATHS", "InputDataPath");
  sp.filePrefix = required(config, "PATHS", "InputFilesPrefix");
  sp.outputPath = required(config, "PATHS", "OutputDataPath");
  sp.outputPreffix = required(config, "PATHS", "FilesOutputPrefix");
  sp.exclusionZoneFile = config.count("PATHS") &&
                                 config.at("PATHS").count("ExclusionZoneFile")
                             ? config.at("PATHS").at("ExclusionZoneFile")
                             : "";
  sp.nzeros = integer(config, "PATHS", "ZeroPadding");
  sp.nstart = integer(config, "TIMESTEPS", "StartingTimeStep");
  sp.nend = integer(config, "TIMESTEPS", "EndingTimeStep");
  sp.text_files = boolean(config, "OUTPUT", "TextFiles");
  sp.vtk_files = boolean(config, "OUTPUT", "VtkFiles", true);
  sp.vtk_diffuse_data = boolean(config, "OUTPUT", "VtkDiffuseData");
  sp.vtk_fluid_data = boolean(config, "OUTPUT", "VtkFluidData");

  const std::string xml = readText(required(config, "PATHS", "XmlFile"));
  sp.h = xmlAttribute(xml, "h");
  sp.mass = xmlAttribute(xml, "massfluid");
  sp.TIMESTEP = xmlParameter(xml, "TimeOut");

  const bool customDomain = boolean(config, "DOMAIN", "CustomDomain");
  if (customDomain) {
    sp.MINX = number(config, "DOMAIN", "DomainMinx");
    sp.MINY = number(config, "DOMAIN", "DomainMiny");
    sp.MINZ = number(config, "DOMAIN", "DomainMinz");
    sp.MAXX = number(config, "DOMAIN", "DomainMaxx");
    sp.MAXY = number(config, "DOMAIN", "DomainMaxy");
    sp.MAXZ = number(config, "DOMAIN", "DomainMaxz");
  } else {
    sp.MINX = xmlAttribute(xml, "pointmin", "x");
    sp.MINY = xmlAttribute(xml, "pointmin", "y");
    sp.MINZ = xmlAttribute(xml, "pointmin", "z");
    sp.MAXX = xmlAttribute(xml, "pointmax", "x");
    sp.MAXY = xmlAttribute(xml, "pointmax", "y");
    sp.MAXZ = xmlAttribute(xml, "pointmax", "z");
  }

  sp.MINTA = number(config, "FOAMPARAMETERS", "MinTrappedAirThreshold");
  sp.MAXTA = number(config, "FOAMPARAMETERS", "MaxTrappedAirThreshold");
  sp.MINWC = number(config, "FOAMPARAMETERS", "MinWaveCrestsThreshold");
  sp.MAXWC = number(config, "FOAMPARAMETERS", "MaxWaveCrestsThreshold");
  sp.MINK = number(config, "FOAMPARAMETERS", "MinKineticEnergyThreshold");
  sp.MAXK = number(config, "FOAMPARAMETERS", "MaxKineticEnergyThreshold");
  sp.KTA = number(config, "FOAMPARAMETERS", "DiffuseTrappedAirMultiplier");
  sp.KWC = number(config, "FOAMPARAMETERS", "DiffuseWaveCrestsMultiplier");
  sp.SPRAY = number(config, "FOAMPARAMETERS", "SprayDensity");
  sp.BUBBLES = number(config, "FOAMPARAMETERS", "BubblesDensity");
  sp.SPRAY_VELOCITY_SCALE = optionalNumber(
      config, "FOAMPARAMETERS", "SprayVelocityScale", 1.0);
  sp.SPRAY_AIR_DRAG = optionalNumber(
      config, "FOAMPARAMETERS", "SprayAirDrag", 0.0);
  sp.LIFEFIME = number(config, "FOAMPARAMETERS", "LifefimeMultiplier");
  sp.KB = number(config, "FOAMPARAMETERS", "BuoyancyControl");
  sp.KD = number(config, "FOAMPARAMETERS", "DragControl");

  if (sp.nstart > sp.nend || sp.MINX >= sp.MAXX || sp.MINY >= sp.MAXY ||
      sp.MINZ >= sp.MAXZ || sp.MINTA >= sp.MAXTA || sp.MINWC >= sp.MAXWC ||
      sp.MINK >= sp.MAXK || sp.SPRAY_VELOCITY_SCALE < 0.0 ||
      sp.SPRAY_AIR_DRAG < 0.0 || sp.SPRAY_AIR_DRAG > 1.0)
    throw std::runtime_error("Invalid range in foam configuration");
  std::filesystem::create_directories(sp.outputPath);
  return sp;
}

} // namespace

int main(int argc, char **argv) {
  if (argc != 2) {
    std::cerr << "Usage: visualsphysics_foam CONFIG.ini\n";
    return 2;
  }
  try {
    auto params = makeParams(readIni(argv[1]));
    std::cout << "VisualSPHysics standalone foam generator\n"
              << "Frames: " << params.nstart << "-" << params.nend << "\n"
              << "Input:  " << params.dataPath << params.filePrefix << "####.vtk\n"
              << "Output: " << params.outputPath << "/" << params.outputPreffix
              << "####.vtk\n";
    DiffuseCalculator calculator(params);
    calculator.runSimulation();
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "ERROR: " << error.what() << '\n';
    return 1;
  }
}
