#!/bin/bash
# Install joycond to handle OS-level Joy-Con bonding on the Pi 4B

set -e

echo "Setting up joycond for OS-level Joy-Con bonding..."

sudo apt-get update
sudo apt-get install -y git cmake libevdev-dev libudev-dev

if [ ! -d "/tmp/joycond" ]; then
    git clone https://github.com/DanielOgorchock/joycond.git /tmp/joycond
fi

cd /tmp/joycond
cmake .
make
sudo make install

sudo systemctl enable joycond
sudo systemctl start joycond

echo "joycond installed and started successfully."
echo "Press the sync button on your Joy-Cons to pair them via Bluetooth."
