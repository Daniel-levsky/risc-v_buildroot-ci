// Declarative pipeline: same steps as GitHub Actions, same Docker image, same Makefile.
// Jenkins only orchestrates; build and test logic lives in the repository.
pipeline {
    agent {
        // Build docker/Dockerfile and run every stage inside it.
        dockerfile {
            dir 'docker'
            // Persistent caches outside the workspace survive between builds.
            // Host passwd/group: ssh in the SSH tests needs a passwd entry for the build uid.
            args '-v rvci-cache:/cache -v /etc/passwd:/etc/passwd:ro -v /etc/group:/etc/group:ro'
        }
    }

    options {
        timestamps()
        timeout(time: 2, unit: 'HOURS')
        buildDiscarder(logRotator(numToKeepStr: '10', artifactNumToKeepStr: '3'))
        disableConcurrentBuilds()
    }

    parameters {
        choice(name: 'RVCI_ARCH', choices: ['riscv64', 'aarch64'],
               description: 'Target architecture (QEMU virt machine)')
        booleanParam(name: 'CLEAN', defaultValue: false,
                     description: 'Remove output/ before building (full rebuild, caches are kept)')
    }

    environment {
        BR2_DL_DIR     = '/cache/dl'
        BR2_CCACHE_DIR = "/cache/ccache-${params.RVCI_ARCH ?: 'riscv64'}"
        // Read by the Makefile; the default covers the very first run of a new
        // job, before Jenkins knows the parameters.
        RVCI_ARCH      = "${params.RVCI_ARCH ?: 'riscv64'}"
    }

    stages {
        // The repository itself is checked out by Jenkins before the agent starts
        // (needed to build docker/Dockerfile); here we only fetch Buildroot.
        stage('Submodules') {
            steps {
                sh 'git submodule update --init --depth 1'
            }
        }

        stage('Unit tests') {
            steps {
                sh 'make unit'
            }
        }

        stage('Build') {
            steps {
                script {
                    if (params.CLEAN) {
                        sh 'make clean'
                    }
                }
                sh 'make build'
            }
        }

        stage('Test') {
            steps {
                sh 'make test'
            }
        }
    }

    post {
        always {
            junit allowEmptyResults: true, testResults: 'reports/**/*.xml'
            archiveArtifacts allowEmptyArchive: true,
                artifacts: "reports/**, output/${env.RVCI_ARCH}/images/Image, output/${env.RVCI_ARCH}/images/fw_jump.*, output/${env.RVCI_ARCH}/images/u-boot.bin, output/${env.RVCI_ARCH}/images/rootfs.ext2, output/${env.RVCI_ARCH}/images/rvci_chardev.ko.debug"
        }
    }
}
