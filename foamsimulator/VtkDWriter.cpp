// VisualSPHysics
// Copyright (C) 2020 Orlando Garcia-Feal orlando@uvigo.es

// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.

// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.

// You should have received a copy of the GNU General Public License
// along with this program.  If not, see <http://www.gnu.org/licenses/>.

#include "LegacyVtkIO.h"
#include "Ops.h"
#include "VtkDWriter.h"

#include <iostream>

VtkDWriter::VtkDWriter(std::string const &name, double xmin, double xmax,
                       double ymin, double ymax, double zmin, double zmax,
                       double h)
    : bc(xmin, xmax, ymin, ymax, zmin, zmax, h), h(h), fileName(name) {}

void VtkDWriter::setData(std::vector<std::array<double, 3>> *d,
                         std::vector<std::array<double, 3>> *v,
                         std::vector<double> *density,
                         double sprayThreshold,
                         double bubblesThreshold) {
  for (long i = 0; i < d->size(); i++) {
    auto p = d->at(i);
    if (p[0] != 0 && p[1] != 0 && p[2] != 0) {
      oparticle tp;
      tp.pos = p;
      tp.vel = v->at(i);
      tp.density = density->at(i);
      bc.addElement(tp, p[0], p[1], p[2]);
    }
  }

  for (auto &bucket : bc.getBuckets()) {
    for (long i = 0; i < bucket.size(); i++) {
      auto newp = bucket[i];
      int psize = 1;
      // Merge very close particles
      for (long j = 0; j < bucket.size(); j++) {
        if (j != i && (ops::magnitude(ops::substract(
                           bucket[i].pos, bucket[j].pos)) < (h / 5))) {
          newp.pos[0] = (newp.pos[0] + bucket[j].pos[0]) / 2.;
          newp.pos[1] = (newp.pos[1] + bucket[j].pos[1]) / 2.;
          newp.pos[2] = (newp.pos[2] + bucket[j].pos[2]) / 2.;

          newp.vel[0] = (newp.vel[0] + bucket[j].vel[0]) / 2.;
          newp.vel[1] = (newp.vel[1] + bucket[j].vel[1]) / 2.;
          newp.vel[2] = (newp.vel[2] + bucket[j].vel[2]) / 2.;
          newp.density = (newp.density + bucket[j].density) / 2.;

          bucket.erase(bucket.begin() + j);
          j--;
          psize++;
        }
      }
      bucket.erase(bucket.begin() + i);
      i--;
      points.push_back(newp.pos);
      velocity.push_back(newp.vel);
      size.push_back(h / (10.0 / std::cbrt(static_cast<double>(psize))));
      particleType.push_back(newp.density < sprayThreshold
                                 ? 0
                                 : (newp.density > bubblesThreshold ? 2 : 1));
    }
  }
}

int VtkDWriter::write() {
  std::string error;
  if (!legacyvtk::writeDiffusePoints(fileName, points, velocity, size,
                                     particleType, error)) {
    std::cerr << "ERROR: " << error << std::endl;
    return 0;
  }
  return 1;
}
