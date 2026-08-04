// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef LEGACYVTKIO_H
#define LEGACYVTKIO_H

#include <array>
#include <string>
#include <vector>

namespace legacyvtk {

struct FluidParticles {
  std::vector<std::array<double, 3>> positions;
  std::vector<std::array<double, 3>> velocities;
  std::vector<double> densities;
};

bool readDualSPHysicsFluid(const std::string &fileName, FluidParticles &data,
                          std::string &error);

bool writeDiffusePoints(const std::string &fileName,
                        const std::vector<std::array<double, 3>> &positions,
                        const std::vector<std::array<double, 3>> &velocities,
                        const std::vector<double> &sizes,
                        const std::vector<int> &particleTypes,
                        std::string &error);

} // namespace legacyvtk

#endif
