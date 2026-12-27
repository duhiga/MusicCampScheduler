import os
import sys
import untangle

def getconfig(attribute, default=None):
    try:
        #if we are deployed in production, use the environment variable
        attr = os.environ[attribute]
    except KeyError:
        #if not, use the config file in the local store
        if default is not None and not os.path.isfile("config/config.xml"):
            return default
        config = untangle.parse("config/config.xml")
        attr = config.root.CampDetails[attribute]
    return default if attr is None else attr

#sets up logging
def log(string):
    print(string)
    #sys.stdout.write(string + '\n')

def debuglog(string):
    if int(getconfig('Debug')) == 1:
        print(string)