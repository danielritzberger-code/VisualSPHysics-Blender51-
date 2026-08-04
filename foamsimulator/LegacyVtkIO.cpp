// SPDX-License-Identifier: GPL-3.0-or-later

#include "LegacyVtkIO.h"

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <sstream>
#include <type_traits>

namespace {

bool hostIsLittleEndian() {
  const std::uint16_t value = 1;
  return *reinterpret_cast<const unsigned char *>(&value) == 1;
}

template <class T> T byteSwap(T value) {
  static_assert(std::is_trivially_copyable<T>::value, "POD required");
  unsigned char bytes[sizeof(T)];
  std::memcpy(bytes, &value, sizeof(T));
  std::reverse(bytes, bytes + sizeof(T));
  std::memcpy(&value, bytes, sizeof(T));
  return value;
}

template <class T> bool readBigEndian(std::istream &input, T &value) {
  input.read(reinterpret_cast<char *>(&value), sizeof(T));
  if (!input)
    return false;
  if (hostIsLittleEndian())
    value = byteSwap(value);
  return true;
}

template <class T> void writeBigEndian(std::ostream &output, T value) {
  if (hostIsLittleEndian())
    value = byteSwap(value);
  output.write(reinterpret_cast<const char *>(&value), sizeof(T));
}

void consumeLineEnding(std::istream &input) {
  if (input.peek() == '\r')
    input.get();
  if (input.peek() == '\n')
    input.get();
}

std::size_t scalarSize(const std::string &type) {
  if (type == "float" || type == "int" || type == "unsigned_int")
    return 4;
  if (type == "double")
    return 8;
  if (type == "char" || type == "unsigned_char")
    return 1;
  return 0;
}

bool skipBinary(std::istream &input, std::size_t bytes) {
  input.seekg(static_cast<std::streamoff>(bytes), std::ios::cur);
  if (!input)
    return false;
  consumeLineEnding(input);
  return true;
}

bool readFloatArray(std::istream &input, std::size_t values,
                    std::vector<double> &result) {
  result.resize(values);
  for (std::size_t i = 0; i < values; ++i) {
    float value = 0.0f;
    if (!readBigEndian(input, value))
      return false;
    result[i] = value;
  }
  consumeLineEnding(input);
  return true;
}

} // namespace

namespace legacyvtk {

bool readDualSPHysicsFluid(const std::string &fileName, FluidParticles &data,
                          std::string &error) {
  std::ifstream input(fileName, std::ios::binary);
  if (!input) {
    error = "cannot open " + fileName;
    return false;
  }

  std::string line;
  std::getline(input, line);
  if (line.rfind("# vtk DataFile Version", 0) != 0) {
    error = "not a legacy VTK file: " + fileName;
    return false;
  }
  std::getline(input, line); // title
  std::getline(input, line); // BINARY
  if (line.find("BINARY") == std::string::npos) {
    error = "only binary legacy VTK is supported";
    return false;
  }
  std::getline(input, line); // DATASET POLYDATA
  if (line.find("POLYDATA") == std::string::npos) {
    error = "only POLYDATA is supported";
    return false;
  }

  std::size_t pointCount = 0;
  while (std::getline(input, line)) {
    if (line.empty())
      continue;
    std::istringstream header(line);
    std::string keyword;
    header >> keyword;
    if (keyword == "POINTS") {
      std::string type;
      header >> pointCount >> type;
      if (type != "float" && type != "double") {
        error = "unsupported POINTS type: " + type;
        return false;
      }
      data.positions.resize(pointCount);
      for (std::size_t i = 0; i < pointCount; ++i) {
        for (int component = 0; component < 3; ++component) {
          if (type == "float") {
            float value;
            if (!readBigEndian(input, value)) {
              error = "truncated POINTS array";
              return false;
            }
            data.positions[i][component] = value;
          } else {
            double value;
            if (!readBigEndian(input, value)) {
              error = "truncated POINTS array";
              return false;
            }
            data.positions[i][component] = value;
          }
        }
      }
      consumeLineEnding(input);
    } else if (keyword == "VERTICES" || keyword == "POLYGONS" ||
               keyword == "LINES" || keyword == "TRIANGLE_STRIPS") {
      std::size_t cells = 0, integers = 0;
      header >> cells >> integers;
      if (!skipBinary(input, integers * sizeof(std::int32_t))) {
        error = "truncated geometry array";
        return false;
      }
    } else if (keyword == "SCALARS") {
      std::string name, type;
      int components = 1;
      header >> name >> type;
      if (header)
        header >> components;
      std::getline(input, line); // LOOKUP_TABLE
      const auto size = scalarSize(type);
      if (!size || !skipBinary(input, pointCount * components * size)) {
        error = "unsupported or truncated SCALARS array " + name;
        return false;
      }
    } else if (keyword == "FIELD") {
      std::string fieldName;
      int arrayCount = 0;
      header >> fieldName >> arrayCount;
      for (int arrayIndex = 0; arrayIndex < arrayCount; ++arrayIndex) {
        if (!std::getline(input, line)) {
          error = "truncated FIELD header";
          return false;
        }
        std::istringstream arrayHeader(line);
        std::string name, type;
        std::size_t components = 0, tuples = 0;
        arrayHeader >> name >> components >> tuples >> type;
        const std::size_t values = components * tuples;
        if (type == "float" && name == "Vel" && components == 3) {
          std::vector<double> flat;
          if (!readFloatArray(input, values, flat)) {
            error = "truncated Vel array";
            return false;
          }
          data.velocities.resize(tuples);
          for (std::size_t i = 0; i < tuples; ++i)
            data.velocities[i] = {flat[3 * i], flat[3 * i + 1], flat[3 * i + 2]};
        } else if (type == "float" && name == "Rhop" && components == 1) {
          if (!readFloatArray(input, values, data.densities)) {
            error = "truncated Rhop array";
            return false;
          }
        } else {
          const auto size = scalarSize(type);
          if (!size || !skipBinary(input, values * size)) {
            error = "unsupported or truncated FIELD array " + name;
            return false;
          }
        }
      }
    }
  }

  if (!pointCount || data.velocities.size() != pointCount ||
      data.densities.size() != pointCount) {
    error = "VTK must contain POINTS, Vel, and Rhop arrays";
    return false;
  }
  return true;
}

bool writeDiffusePoints(const std::string &fileName,
                        const std::vector<std::array<double, 3>> &positions,
                        const std::vector<std::array<double, 3>> &velocities,
                        const std::vector<double> &sizes,
                        const std::vector<int> &particleTypes,
                        std::string &error) {
  const std::size_t count = positions.size();
  if (velocities.size() != count || sizes.size() != count ||
      particleTypes.size() != count) {
    error = "diffuse output arrays have different lengths";
    return false;
  }
  std::ofstream output(fileName, std::ios::binary | std::ios::trunc);
  if (!output) {
    error = "cannot create " + fileName;
    return false;
  }

  output << "# vtk DataFile Version 3.0\nVisualSPHysics diffuse particles\nBINARY\n"
         << "DATASET POLYDATA\nPOINTS " << count << " float\n";
  for (const auto &point : positions)
    for (double component : point)
      writeBigEndian(output, static_cast<float>(component));
  output << "\nVERTICES " << count << " " << (count * 2) << "\n";
  for (std::size_t i = 0; i < count; ++i) {
    writeBigEndian(output, std::int32_t(1));
    writeBigEndian(output, static_cast<std::int32_t>(i));
  }
  output << "\nPOINT_DATA " << count << "\nFIELD FieldData 3\n";
  output << "Velocity 3 " << count << " float\n";
  for (const auto &velocity : velocities)
    for (double component : velocity)
      writeBigEndian(output, static_cast<float>(component));
  output << "\nSize 1 " << count << " float\n";
  for (double size : sizes)
    writeBigEndian(output, static_cast<float>(size));
  output << "\nParticleType 1 " << count << " int\n";
  for (int type : particleTypes)
    writeBigEndian(output, static_cast<std::int32_t>(type));
  output << '\n';
  if (!output) {
    error = "failed while writing " + fileName;
    return false;
  }
  return true;
}

} // namespace legacyvtk
