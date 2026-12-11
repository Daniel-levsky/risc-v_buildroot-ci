// Declarative pipeline: same steps as GitHub Actions, same Docker image, same Makefile.
// Jenkins only orchestrates; build and test logic lives in the repository.
pipeline {
    agent {
        // Build docker/Dockerfile and run every stage inside it.
        dockerfile {
            dir 'docker'
            // Persistent caches outside the workspace survive between builds.
            args '-v rvci-cache:/cache'
        }
    }

    options {
        timestamps()
        timeout(time: 2, unit: 'HOURS')
        buildDiscarder(logRotator(numToKeepStr: '10', artifactNumToKeepStr: '3'))
        disableConcurrentBuilds()
    }

    parameters {
        booleanParam(name: 'CLEAN', defaultValue: false,
                     description: 'Remove output/ before building (full rebuild, caches are kept)')
    }

    environment {
        BR2_DL_DIR     = '/cache/dl'
        BR2_CCACHE_DIR = '/cache/ccache'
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
            junit allowEmptyResults: true, testResults: 'reports/*.xml'
            archiveArtifacts allowEmptyArchive: true,
                artifacts: 'reports/**, output/images/Image, output/images/fw_jump.bin, output/images/fw_jump.elf, output/images/rootfs.ext2'
        }
    }
}
